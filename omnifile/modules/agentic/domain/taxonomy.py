"""Deterministic post-processing of the taxonomy the model proposes.

The system prompt used to carry ~15 lines begging the model to normalise
``Recommender System`` / ``Recommender Systems`` / ``Recommendation Systems``
into one folder. That instruction exists because the failure was observed --
and an instruction is not a mechanism: the same prompt produced two folders for
one topic on one run and one on the next, which is a duplicate directory the
user then has to merge by hand.

This module makes it structural instead. Every rule here is pure and applied
*after* parsing, so the outcome no longer depends on whether the model was
paying attention. The model still decides what a cluster *means*; it no longer
gets the last word on how that meaning is spelled.

Pure domain: no I/O, no LLM, no filesystem.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from nltk.stem import PorterStemmer

from omnifile.modules.agentic.domain.entities import SchemeFolder

# Words carrying no categorising information -- two folders differing only by
# one of these are the same folder. Kept small on purpose: an aggressive list
# collapses genuinely distinct categories (the "Machine Learning" /
# "Deep Learning" failure), which is far worse than leaving a near-duplicate.
_NOISE_WORDS = frozenset({"the", "a", "an", "of", "and", "my", "misc", "other", "general"})

# The same Porter stemmer the BM25 retriever already uses
# (retrieval/application/sparse_retriever.py) -- no corpus, no nltk.download(),
# no network call at import. Reused rather than hand-rolling a pluraliser
# because the cases that actually matter here need real stemming, not an -s
# rule: "Recommendation Systems" and "Recommender Systems" are the same folder
# and only share a stem ("recommend"), never a suffix-stripped form.
_STEMMER = PorterStemmer()


def stem(word: str) -> str:
    """Comparison-only stem. Never shown to a user.

    The displayed name is always whichever spelling the model produced first,
    so an over-aggressive stem can merge two folders but can never rename one
    into something ungrammatical.
    """
    return _STEMMER.stem(word.lower())


def comparison_key(name: str) -> str:
    """The key two folder names share when they mean the same thing.

    Casefolded, punctuation-flattened, noise words dropped, each remaining word
    stemmed, then sorted -- so ``Recommender Systems``, ``Recommendation
    System`` and ``System, Recommender`` all collapse to one key. Sorting is
    what handles the reordering case; without it ``Deep Learning`` and
    ``Learning Deep`` stay distinct for no useful reason.

    Stemming is deliberately not applied across whole categories: ``Machine
    Learning`` and ``Deep Learning`` share the ``learn`` stem but differ on the
    other word, so they stay distinct. That is the failure worth protecting
    against -- merging genuine siblings is far worse than leaving a
    near-duplicate, because the user cannot see what was lost.
    """
    words = [
        stem(word)
        for word in "".join(c if c.isalnum() else " " for c in name).split()
    ]
    meaningful = [w for w in words if w not in _NOISE_WORDS]
    # Falling back to the full word list rather than returning "" when a name is
    # entirely noise words: an empty key would make every such folder identical
    # to every other, silently merging "Misc" and "Other" and "General" into one.
    return " ".join(sorted(meaningful or words))


def merge_duplicate_folders(folders: list[SchemeFolder]) -> list[SchemeFolder]:
    """Fold folders whose paths mean the same thing into one, preserving order.

    Compared level by level, so ``AI/Recommender Systems`` and
    ``AI/Recommender System`` merge while ``AI/Machine Learning`` and
    ``Work/Machine Learning`` stay apart -- the parent is part of the identity,
    which is the whole point of having a hierarchy.

    The first spelling seen wins the display name. Arbitrary, but stable and
    order-preserving, which matters more than which spelling: a user re-running
    organization on an unchanged folder should see the same names back.
    """
    merged: "OrderedDict[tuple[str, ...], SchemeFolder]" = OrderedDict()
    for folder in folders:
        key = tuple(comparison_key(part) for part in folder.name.split("/"))
        existing = merged.get(key)
        if existing is None:
            merged[key] = folder
            continue
        # Same category, different spelling: keep the first name, take the
        # union of the members. Paths are deduplicated because a model listing
        # one file under both spellings would otherwise plan two moves for it,
        # and the second would collide with the first and land as "x (2).pdf".
        seen = {str(p) for p in existing.file_paths}
        for path in folder.file_paths:
            if str(path) not in seen:
                seen.add(str(path))
                existing.file_paths.append(path)
        # Confidence is the weakest of the merged parts: combining a confident
        # group with a doubtful one does not make the doubtful half certain.
        existing.confidence = weakest_confidence(existing.confidence, folder.confidence)
    return list(merged.values())


CONFIDENCE_ORDER = {"unknown": 0, "low": 1, "medium": 2, "high": 3}


def normalise_confidence(raw: object) -> str:
    """Coerce the model's confidence to one of the four known levels.

    Accepts the numeric form too (models answer ``0.94`` at least as often as
    ``"high"`` when a schema does not forbid it). Anything unrecognised becomes
    ``"unknown"`` -- the level that gets a file left where it is, so a
    malformed answer fails toward doing nothing.
    """
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if raw >= 0.8:
            return "high"
        if raw >= 0.55:
            return "medium"
        if raw > 0:
            return "low"
        return "unknown"
    text = str(raw or "").strip().lower()
    return text if text in CONFIDENCE_ORDER else "unknown"


def weakest_confidence(*levels: str) -> str:
    """The least confident of several levels."""
    return min(levels, key=lambda level: CONFIDENCE_ORDER.get(level, 0))


def _tokens(name: str) -> frozenset[str]:
    return frozenset(comparison_key(name).split())


def canonicalise(proposed: str, taxonomy) -> tuple[str, str]:
    """Map a model-proposed category onto the canonical taxonomy.

    Returns ``(final_name, how)`` where ``how`` is one of ``exact``, ``alias``,
    ``fuzzy``, ``fallback`` or ``passthrough`` -- carried so the plan can tell
    the user *why* a folder is called what it is, and so a deployment tuning its
    alias table can see what is falling through to fuzzy matching.

    The resolution order is strictest first, and stops at the first hit:

    1. exact  -- the stemmed key of the whole path matches a canonical entry.
    2. alias  -- the whole path, or any single segment, is a configured synonym.
                 This is the only rule that can bridge "CV" to "Computer
                 Vision"; stemming provably cannot, since they share no letters
                 in common beyond coincidence.
    3. fuzzy  -- enough stemmed tokens overlap a canonical entry to be confident
                 (``match_threshold``). Scoped by leaf first so "Contracts"
                 under a wrong parent still lands in "Legal/Contracts".
    4. fallback -- nothing matched well enough. Deliberately NOT "nearest
                 category regardless": filing a document confidently in the
                 wrong place is worse than filing it somewhere honestly named.

    With an empty taxonomy every proposal is ``passthrough``, which is exactly
    the emergent behaviour that shipped before this layer existed.
    """
    if not getattr(taxonomy, "enabled", False):
        return proposed, "passthrough"

    canonical_keys = {comparison_key(c): c for c in taxonomy.categories}
    leaf_keys: dict[str, str] = {}
    for category in taxonomy.categories:
        leaf_keys.setdefault(comparison_key(category.split("/")[-1]), category)

    key = comparison_key(proposed)
    if key in canonical_keys:
        return canonical_keys[key], "exact"

    lowered = proposed.strip().lower()
    if lowered in taxonomy.aliases:
        return taxonomy.aliases[lowered], "alias"
    segments = [s.strip() for s in proposed.split("/") if s.strip()]
    # Leaf first: the model's last segment is the specific claim, and its
    # parent is more often the part it got wrong.
    for segment in reversed(segments):
        if segment.lower() in taxonomy.aliases:
            return taxonomy.aliases[segment.lower()], "alias"

    if segments:
        leaf_key = comparison_key(segments[-1])
        if leaf_key in leaf_keys:
            return leaf_keys[leaf_key], "exact"

    proposed_tokens = _tokens(proposed)
    proposed_leaf = _tokens(segments[-1]) if segments else frozenset()
    if proposed_tokens:
        best, best_score = None, 0.0
        for category in taxonomy.categories:
            overlap = proposed_tokens & _tokens(category)
            if not overlap:
                continue
            # The LEAF must contribute. A category's identity is its last
            # segment; the parent is context. Without this, "Personal/
            # Illustrations" matched "Personal/Identity Documents" on the word
            # "Personal" alone -- scoring 0.5 against the shorter side and
            # sailing past the threshold -- which filed an illustration into
            # identity documents. Sharing a parent is not evidence of sharing a
            # category, and for a folder like Identity Documents the cost of
            # that mistake is not symmetric with the benefit.
            if proposed_leaf and not (proposed_leaf & _tokens(category.split("/")[-1])):
                continue
            # Scored against the SHORTER side so a two-word proposal matching
            # both words of a two-word leaf scores 1.0 even when the canonical
            # path also carries a parent the proposal never mentioned.
            score = len(overlap) / min(len(proposed_tokens), len(_tokens(category)))
            if score > best_score:
                best, best_score = category, score
        if best is not None and best_score >= taxonomy.match_threshold:
            return best, "fuzzy"

    return taxonomy.fallback_category, "fallback"


def is_generic(name: str, generic_names) -> bool:
    """True when a proposed name means "the classifier gave up".

    Checked per segment, so ``Work/Misc`` is caught as readily as ``Misc``.
    These are filtered rather than created: the review lane already tells the
    user which files were not confidently placed, and a directory called
    ``Unsorted`` adds a second, worse channel for the same information.
    """
    return any(
        segment.strip().lower() in generic_names
        for segment in (name or "").split("/")
        if segment.strip()
    )


@dataclass(frozen=True)
class FolderNode:
    """One node of the proposed tree, for display only.

    The plan itself stays a flat list of moves -- this is a view over it. Two
    representations of the same decision, with the flat one authoritative:
    building moves from a tree would mean the safety checks run against a
    structure the user did not literally approve line by line.
    """

    name: str
    path: str
    rationale: str
    confidence: str
    file_paths: tuple[Path, ...]
    children: tuple["FolderNode", ...]

    @property
    def total_files(self) -> int:
        """Files here and everywhere below -- what a collapsed row should show."""
        return len(self.file_paths) + sum(c.total_files for c in self.children)


def build_tree(folders: list[SchemeFolder]) -> list[FolderNode]:
    """Expand ``"AI/Computer Vision"``-style paths into a real nested tree.

    Intermediate levels the model never named explicitly are synthesised (a
    scheme containing only ``AI/Computer Vision`` still yields an ``AI`` parent
    holding it), because otherwise the tree the user approves would not match
    the directories the moves are about to create.
    """
    # Mutable during construction, frozen into FolderNodes at the end -- the
    # nodes are shared with the API layer and nothing downstream should be able
    # to edit a plan after it was built.
    scratch: dict[str, dict] = {}

    def ensure(path: str) -> dict:
        node = scratch.get(path)
        if node is not None:
            return node
        parent_path, _, name = path.rpartition("/")
        node = {
            "name": name or path, "path": path, "rationale": "",
            "confidence": "high", "file_paths": [], "children": [],
        }
        scratch[path] = node
        if parent_path:
            ensure(parent_path)["children"].append(node)
        return node

    roots: list[dict] = []
    for folder in folders:
        node = ensure(folder.name)
        node["rationale"] = folder.rationale
        node["confidence"] = folder.confidence
        node["file_paths"] = list(folder.file_paths)

    for path, node in scratch.items():
        if "/" not in path:
            roots.append(node)

    def freeze(node: dict) -> FolderNode:
        return FolderNode(
            name=node["name"], path=node["path"], rationale=node["rationale"],
            confidence=node["confidence"], file_paths=tuple(node["file_paths"]),
            children=tuple(freeze(child) for child in node["children"]),
        )

    return [freeze(node) for node in roots]
