"""Taxonomy shaping: duplicate merging, confidence, and tree building.

These rules used to live in the system prompt as instructions to the model.
They are tested here because they are now guarantees rather than requests --
the point of moving them was that a prompt can be ignored and a pure function
cannot.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from omnifile.modules.agentic.domain.entities import SchemeFolder
from omnifile.modules.agentic.domain.taxonomy import (
    build_tree,
    comparison_key,
    merge_duplicate_folders,
    normalise_confidence,
    stem,
    weakest_confidence,
)


# ── name normalisation ──────────────────────────────────────────────────────


@pytest.mark.parametrize("a,b", [
    ("Recommender Systems", "Recommender System"),
    ("Recommender Systems", "recommender systems"),
    # Only a stem catches this pair -- no suffix rule turns "recommendation"
    # and "recommender" into the same string.
    ("Recommender Systems", "Recommendation Systems"),
    ("Large Language Models", "large language model"),
    ("Categories", "Category"),
    ("The Reports", "Report"),
    # Word order is not meaningful in a folder name.
    ("Deep Learning", "Learning Deep"),
])
def test_same_topic_shares_a_key(a, b):
    assert comparison_key(a) == comparison_key(b)


@pytest.mark.parametrize("a,b", [
    # The failure that matters most: these are siblings, not synonyms.
    ("Machine Learning", "Deep Learning"),
    ("Computer Vision", "Natural Language Processing"),
    ("Personal", "Work"),
    ("Invoices", "Certificates"),
])
def test_distinct_topics_keep_distinct_keys(a, b):
    assert comparison_key(a) != comparison_key(b)


def test_a_name_of_only_noise_words_is_not_collapsed_to_empty():
    """An empty key would silently merge every vague folder into one."""
    assert comparison_key("Misc") != comparison_key("Other")
    assert comparison_key("Misc") != ""


def test_stem_is_stable_for_a_word_with_no_suffix():
    assert stem("Finance") == stem("finance")


# ── duplicate merging ───────────────────────────────────────────────────────


def test_merges_spelling_variants_into_one_folder():
    folders = [
        SchemeFolder("Recommender Systems", "a", [Path("/f/1.pdf")]),
        SchemeFolder("Recommender System", "b", [Path("/f/2.pdf")]),
        SchemeFolder("Recommendation Systems", "c", [Path("/f/3.pdf")]),
    ]
    merged = merge_duplicate_folders(folders)
    assert len(merged) == 1
    assert merged[0].name == "Recommender Systems"   # first spelling wins
    assert len(merged[0].file_paths) == 3


def test_merging_respects_the_parent():
    """Same leaf under different parents is two different folders."""
    folders = [
        SchemeFolder("AI/Machine Learning", "", [Path("/f/1.pdf")]),
        SchemeFolder("Work/Machine Learning", "", [Path("/f/2.pdf")]),
    ]
    assert len(merge_duplicate_folders(folders)) == 2


def test_merging_deduplicates_shared_files():
    """A file listed under both spellings must not be planned twice.

    Two moves for one file would race: the second finds the source gone, or
    lands as "x (2).pdf" beside the first.
    """
    shared = Path("/f/1.pdf")
    folders = [
        SchemeFolder("Papers", "", [shared]),
        SchemeFolder("Paper", "", [shared, Path("/f/2.pdf")]),
    ]
    merged = merge_duplicate_folders(folders)
    assert [str(p) for p in merged[0].file_paths].count(str(shared)) == 1


def test_merged_confidence_is_the_weakest_part():
    folders = [
        SchemeFolder("Papers", "", [Path("/f/1.pdf")], confidence="high"),
        SchemeFolder("Paper", "", [Path("/f/2.pdf")], confidence="low"),
    ]
    assert merge_duplicate_folders(folders)[0].confidence == "low"


def test_merging_preserves_input_order():
    """A re-run over an unchanged corpus should produce the same plan."""
    folders = [
        SchemeFolder("Zebra", "", [Path("/f/1.pdf")]),
        SchemeFolder("Apple", "", [Path("/f/2.pdf")]),
    ]
    assert [f.name for f in merge_duplicate_folders(folders)] == ["Zebra", "Apple"]


# ── confidence ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw,expected", [
    ("high", "high"), ("HIGH", "high"), (" Medium ", "medium"),
    ("low", "low"), ("unknown", "unknown"),
    # Models answer numerically at least as often as with a label.
    (0.94, "high"), (0.6, "medium"), (0.2, "low"), (0.0, "unknown"),
    # Anything unrecognised fails toward doing nothing.
    ("very sure", "unknown"), (None, "unknown"), ("", "unknown"),
])
def test_confidence_normalisation(raw, expected):
    assert normalise_confidence(raw) == expected


def test_weakest_confidence():
    assert weakest_confidence("high", "low", "medium") == "low"
    assert weakest_confidence("high", "high") == "high"


# ── tree building ───────────────────────────────────────────────────────────


def test_builds_a_nested_tree_from_flat_paths():
    scheme = [
        SchemeFolder("AI/Computer Vision", "cv", [Path("/f/yolo.pdf")]),
        SchemeFolder("AI/Machine Learning", "ml", [Path("/f/sk.pdf")]),
        SchemeFolder("Personal/IDs", "ids", [Path("/f/id.pdf")]),
    ]
    roots = build_tree(scheme)
    assert [r.name for r in roots] == ["AI", "Personal"]
    ai = roots[0]
    assert [c.name for c in ai.children] == ["Computer Vision", "Machine Learning"]
    assert ai.children[0].path == "AI/Computer Vision"


def test_synthesises_parents_nobody_named():
    """The tree must match the directories the moves will create."""
    roots = build_tree([SchemeFolder("A/B/C", "", [Path("/f/1.pdf")])])
    assert len(roots) == 1 and roots[0].name == "A"
    assert roots[0].children[0].name == "B"
    assert roots[0].children[0].children[0].name == "C"


def test_total_files_counts_the_whole_subtree():
    scheme = [
        SchemeFolder("AI", "", [Path("/f/a.pdf")]),
        SchemeFolder("AI/Computer Vision", "", [Path("/f/b.pdf"), Path("/f/c.pdf")]),
    ]
    assert build_tree(scheme)[0].total_files == 3


def test_a_single_level_scheme_still_builds():
    roots = build_tree([SchemeFolder("Finance", "", [Path("/f/1.pdf")])])
    assert len(roots) == 1 and roots[0].children == ()
