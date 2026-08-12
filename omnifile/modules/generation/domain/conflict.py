"""Spotting retrieved passages that state different values for the same thing.

The failure this exists for is specific and common in a document corpus: two
versions of the same contract, an invoice and its revision, last quarter's deck
and this quarter's. Retrieval happily returns both, and a model asked "what are
the payment terms?" picks one and states it with total confidence. The user
never learns the other existed.

Scope is deliberately narrow -- **numeric disagreement about a shared subject**,
and nothing else. This is not a fact-checker, a claim verifier, or a
hallucination classifier; those were explicitly out of scope, and each would be
a far larger thing that fails in far stranger ways. Contradictions expressed in
prose ("the deal closed" vs "the deal fell through") are not detected at all.

What it optimises for is *precision over recall*: a false positive puts a
misleading "sources disagree" warning on a correct answer, which trains users to
ignore warnings, and a warning nobody reads protects nobody. So the bar is
high -- same kind of quantity, different value, and enough shared wording that
the two figures are plainly about the same subject. It will miss real conflicts,
and that is the intended trade.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from omnifile.modules.shared.schemas import SearchResult

# A quantity: optional currency, digits with optional separators/decimals,
# optional scale word or percent. Deliberately not a general number matcher --
# bare integers are far too common in prose ("section 3", "page 12") to compare.
_QUANTITY = re.compile(
    r"(?P<currency>[$€£])?\s*"
    r"(?P<number>\d[\d,]*(?:\.\d+)?)\s*"
    r"(?P<suffix>%|percent|million|billion|thousand|k\b|m\b|bn\b|"
    r"days?|weeks?|months?|years?)?",
    re.IGNORECASE,
)

_SCALE = {
    "thousand": 1_000, "k": 1_000,
    "million": 1_000_000, "m": 1_000_000,
    "billion": 1_000_000_000, "bn": 1_000_000_000,
}

_DURATION = {"day", "days", "week", "weeks", "month", "months", "year", "years"}

# Words that carry no subject meaning, so they must not count toward the
# "these two figures are about the same thing" overlap test.
_STOPWORDS = frozenset(
    """a an and are as at be been between by for from had has have in into is it its
    of on or over per that the their there these this to under up was were what when
    which will with within was our we you your they them than then""".split()
)

_WORD = re.compile(r"[a-z][a-z\-']+")

# How many shared subject words two figures need before they are treated as
# claims about the same thing. Two is low enough to catch "payment terms ...
# days" across differently-worded documents and high enough that an incidental
# shared "total" alone will not trigger it.
_MIN_SHARED_WORDS = 2

# Words either side of a figure that form its subject. Wide enough to reach the
# noun phrase a number belongs to, narrow enough not to swallow the sentence.
_WINDOW_BEFORE = 8
_WINDOW_AFTER = 3


@dataclass(frozen=True)
class Conflict:
    """Two retrieved passages stating different values for one shared subject."""

    markers: tuple[str, str]
    values: tuple[str, str]
    #: The words both passages used around their figure -- what makes them
    #: comparable, and what the user is shown so they can judge the call.
    subject: str


@dataclass(frozen=True)
class _Claim:
    marker: str
    kind: str
    value: float
    #: The quantity exactly as the document wrote it, for display.
    literal: str
    subject: frozenset[str]


def find_conflicts(sources: "dict[str, SearchResult]") -> list[Conflict]:
    """Numeric disagreements between distinct retrieved passages.

    Compares across passages only. A single document listing several figures is
    ordinary content, not a contradiction, and flagging it would fire on every
    invoice and price list in the corpus.
    """
    claims: list[_Claim] = []
    for marker, result in sources.items():
        claims.extend(_claims_in(marker, result.text))

    conflicts: list[Conflict] = []
    reported: set[tuple[str, str, str]] = set()

    for i, left in enumerate(claims):
        for right in claims[i + 1:]:
            if left.marker == right.marker or left.kind != right.kind:
                continue
            if _same_value(left.value, right.value):
                continue
            shared = left.subject & right.subject
            if len(shared) < _MIN_SHARED_WORDS:
                continue

            subject = " ".join(sorted(shared))
            pair = tuple(sorted((left.marker, right.marker)))
            # One report per (passage pair, subject): a contract repeating its
            # own figure would otherwise produce the same warning several times.
            key = (pair[0], pair[1], subject)
            if key in reported:
                continue
            reported.add(key)

            ordered = sorted((left, right), key=lambda c: int(c.marker))
            conflicts.append(
                Conflict(
                    markers=(ordered[0].marker, ordered[1].marker),
                    values=(ordered[0].literal, ordered[1].literal),
                    subject=subject,
                )
            )
    return conflicts


def _claims_in(marker: str, text: str) -> list[_Claim]:
    claims: list[_Claim] = []
    lowered = text.lower()
    for match in _QUANTITY.finditer(text):
        parsed = _normalise(match)
        if parsed is None:
            continue
        kind, value = parsed
        subject = _subject_around(lowered, match.start(), match.end())
        if not subject:
            continue
        claims.append(
            _Claim(
                marker=marker,
                kind=kind,
                value=value,
                literal=match.group(0).strip(),
                subject=subject,
            )
        )
    return claims


def _normalise(match: "re.Match[str]") -> "tuple[str, float] | None":
    """Quantity -> (kind, comparable value), or None when it is not comparable.

    A bare number with no currency, unit or percent is skipped: comparing those
    across documents produces noise ("clause 5" vs "clause 8"), never a fact a
    user needed warning about.
    """
    raw = match.group("number").replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        return None

    currency = match.group("currency")
    suffix = (match.group("suffix") or "").lower().strip()

    if suffix in ("%", "percent"):
        return "percent", value
    if suffix in _DURATION:
        # Compared in days so "30 days" and "1 month" are the same kind, though
        # only exact-unit equality is claimed -- see _same_value.
        factor = {"day": 1, "week": 7, "month": 30, "year": 365}[suffix.rstrip("s")]
        return "duration", value * factor
    if currency:
        return "currency", value * _SCALE.get(suffix, 1)
    if suffix in _SCALE:
        return "scaled", value * _SCALE[suffix]
    return None


def _same_value(left: float, right: float) -> bool:
    """Equality with a tolerance, so "$4M" and "$4,000,000" are not a conflict."""
    if left == right:
        return True
    largest = max(abs(left), abs(right))
    return largest > 0 and abs(left - right) / largest < 0.001


def _subject_around(lowered: str, start: int, end: int) -> frozenset[str]:
    before = _WORD.findall(lowered[:start])[-_WINDOW_BEFORE:]
    after = _WORD.findall(lowered[end:])[:_WINDOW_AFTER]
    return frozenset(w for w in (*before, *after) if w not in _STOPWORDS)
