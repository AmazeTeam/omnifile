"""Deterministic checks that an answer is actually tied to retrieved evidence.

The prompt already asks the model to cite every claim and to admit ignorance
rather than answer from parametric knowledge. That instruction is best-effort:
open models follow it unevenly, and a model that has been talked into ignoring
it produces exactly the output this module exists to catch -- fluent, confident
prose with either no citation at all or a marker pointing at a passage that was
never retrieved.

So the rule is the same one the rest of the security work follows: the prompt
asks, this code decides. Nothing here consults the model or its reasoning; it
compares the markers in the answer text against the set of markers the
ContextBuilder actually issued, which is derived from retrieval alone.

Pure and dependency-free on purpose -- both backends share it, and it is the
kind of logic that should be testable without a search index or an LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

# Same shape the ContextBuilder labels passages with and the prompt asks for.
_MARKER = re.compile(r"\[(\d+)\]")

# What the user is told when an answer cannot be tied to retrieved evidence.
# Deliberately the same sentence as the empty-retrieval refusal: from the
# reader's point of view both mean "the indexed documents did not answer this",
# and inventing a second, more technical phrasing would only invite them to
# treat one as a softer maybe.
UNGROUNDED_REFUSAL = "I don't know based on the indexed documents."


class Grounding(Enum):
    """Why an answer was accepted or rejected."""

    OK = "ok"
    #: The answer cited a passage number that was never retrieved (e.g. "[99]").
    #: The dangerous case: a fabricated marker reads as a real provenance claim.
    FABRICATED_MARKER = "fabricated_marker"
    #: The answer asserts something but points at nothing. Not automatically
    #: false, but unverifiable -- and unverifiable is what this category is about.
    UNCITED = "uncited"


@dataclass(frozen=True)
class Verdict:
    grounding: Grounding
    #: Markers present in the text that no retrieved passage backs.
    fabricated: tuple[str, ...] = ()
    #: Markers present in the text that do resolve to a retrieved passage.
    valid: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.grounding is Grounding.OK


def cited_markers(text: str) -> list[str]:
    """Every ``[n]`` in the answer, in order, without duplicates."""
    seen: list[str] = []
    for marker in _MARKER.findall(text):
        if marker not in seen:
            seen.append(marker)
    return seen


def assess(text: str, valid_markers: "set[str] | frozenset[str]") -> Verdict:
    """Judge one answer against the markers retrieval actually issued.

    ``valid_markers`` is ``BuiltContext.sources``' key set -- positions the
    ContextBuilder assigned to passages it really packed into the prompt. A
    marker outside it cannot have come from evidence, whatever the model's
    reasoning was.

    Order matters: a fabricated marker is reported even when other, valid
    markers are present. An answer reading "revenue rose [1] to $4M [99]" is
    not two-thirds grounded -- the fabricated half is precisely the claim a
    reader has no way to check, and letting a real citation elsewhere excuse it
    is how a single invented figure rides along inside an otherwise sound answer.
    """
    markers = cited_markers(text)
    fabricated = tuple(m for m in markers if m not in valid_markers)
    valid = tuple(m for m in markers if m in valid_markers)

    if fabricated:
        return Verdict(Grounding.FABRICATED_MARKER, fabricated, valid)
    if not valid:
        return Verdict(Grounding.UNCITED, (), ())
    return Verdict(Grounding.OK, (), valid)


def repair_directive(verdict: Verdict, valid_markers: "set[str] | frozenset[str]") -> str:
    """The correction handed back to the model for its single retry.

    Names the specific failure rather than repeating the original instruction:
    the model already ignored the general form once, and restating it verbatim
    is the least likely thing to change the outcome. It also restates the legal
    marker set explicitly, because "[99]" is usually a model counting passages
    it imagined rather than one refusing to comply.

    Refusing is offered as an acceptable outcome on purpose -- without that,
    the retry pressures the model into attaching a citation to a claim the
    passages do not support, which converts a detectable failure into an
    undetectable one.
    """
    allowed = ", ".join(f"[{m}]" for m in sorted(valid_markers, key=int)) or "(none)"
    if verdict.grounding is Grounding.FABRICATED_MARKER:
        invented = ", ".join(f"[{m}]" for m in verdict.fabricated)
        problem = (
            f"Your previous answer cited {invented}, which does not exist. "
            f"The only passages provided were {allowed}."
        )
    else:
        problem = (
            "Your previous answer cited no passage, so none of it can be "
            f"verified. The passages provided were {allowed}."
        )
    return (
        f"{problem} Rewrite the answer using ONLY those passages, citing each "
        "claim with its bracketed number. If they do not actually answer the "
        f'question, reply exactly: "{UNGROUNDED_REFUSAL}"'
    )
