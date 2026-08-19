"""Path-safety tests for the hierarchical taxonomy.

``sanitize_folder_path`` replaced a single-segment sanitiser that stripped every
separator -- which is what made the old version safe against a model naming a
path. The new one must accept ``AI/Computer Vision`` while still refusing
everything the old one refused, so these tests exist to pin the difference.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from omnifile.modules.agentic.domain.path_safety import (
    sanitize_folder_path,
    sanitize_segment,
    validate_move,
)


# ── what must be accepted ───────────────────────────────────────────────────


@pytest.mark.parametrize("raw,expected", [
    ("AI", "AI"),
    ("AI/Computer Vision", "AI/Computer Vision"),
    ("AI/Computer Vision/YOLO", "AI/Computer Vision/YOLO"),
    ("Personal/IDs", "Personal/IDs"),
    # Backslashes are a legitimate separator on the platform this ships on.
    ("Work\\Reports", "Work/Reports"),
    # Collapsed separators are a typo, not a level.
    ("AI//Machine Learning", "AI/Machine Learning"),
    ("AI/ /Machine Learning", "AI/Machine Learning"),
    # Surrounding whitespace is not meaningful.
    ("  Finance / Invoices  ", "Finance/Invoices"),
])
def test_accepts_real_taxonomy_paths(raw, expected):
    assert sanitize_folder_path(raw) == expected


# ── what must be refused ────────────────────────────────────────────────────


@pytest.mark.parametrize("raw", [
    "",
    "   ",
    "..",
    "../..",
    "../../Windows/System32",
    "/etc/passwd",
    "\\Windows",
    "C:/Windows",
    "C:\\Windows\\System32",
    "c:relative",
    "//server/share",
    "...",
    ". ",
])
def test_refuses_absolute_and_traversal(raw):
    """Refused outright rather than relativised.

    Quietly turning "C:/Windows/System32" into "Windows/System32" under the
    user's folder would convert a nonsense answer into a plausible-looking
    move -- the failure is silent and the result looks deliberate.
    """
    assert sanitize_folder_path(raw) is None


def test_traversal_anywhere_rejects_the_whole_name():
    """Dropping the '..' and keeping the rest would rewrite "AI/../../etc" into
    "AI/etc" -- a different, plausible-looking destination the model never
    proposed. validate_move refuses any path containing '..' outright, and the
    two gates disagreeing about what traversal means is how something slips
    between them."""
    assert sanitize_folder_path("AI/../../../etc") is None
    assert sanitize_folder_path("AI/./Vision") is None


@pytest.mark.parametrize("name", [
    "CON", "con", "PRN", "aux", "NUL", "COM1", "lpt9", "con.txt",
])
def test_refuses_windows_reserved_device_names(name):
    """Creating one raises OSError mid-run, after earlier moves already landed."""
    assert sanitize_segment(name) is None


def test_reserved_name_drops_only_its_own_level():
    assert sanitize_folder_path("Work/CON/Reports") == "Work/Reports"


@pytest.mark.parametrize("raw,expected", [
    ('Re<>port"s', "Re port s"),
    ("Trailing dots...", "Trailing dots"),
    ("Trailing space   ", "Trailing space"),
    ("a\x00b", "a b"),
])
def test_strips_characters_windows_cannot_store(raw, expected):
    assert sanitize_segment(raw) == expected


@pytest.mark.parametrize("raw", [
    "Reports\nINFO fake log line",   # forges a second log entry
    "Reports\x1b[31m",               # recolours an operator's terminal
    "Reports\x9b0m",                 # C1 CSI -- the same attack, one byte
    "Reports\x00",                   # PostgreSQL text columns reject NUL
])
def test_control_characters_never_survive_into_a_folder_name(raw):
    """A folder name reaches two interpreting sinks: the filesystem and the log
    line execute_moves writes for every move. Neither C0 nor C1 controls are
    legitimate in a folder name, and both are removed here rather than escaped
    again at each sink."""
    cleaned = sanitize_segment(raw)
    assert cleaned is not None
    assert all(ord(c) >= 0x20 and not (0x7f <= ord(c) <= 0x9f) for c in cleaned)
    assert cleaned.startswith("Reports")


def test_a_name_of_only_control_characters_is_refused():
    assert sanitize_segment("\x1b\x9b\x00") is None


def test_depth_is_truncated_not_rejected():
    """Too-deep is a preference violation, not an attack: keep the useful head."""
    deep = "A/B/C/D/E/F"
    assert sanitize_folder_path(deep, max_depth=3) == "A/B/C"
    assert sanitize_folder_path(deep, max_depth=1) == "A"


def test_segment_length_is_capped():
    assert len(sanitize_folder_path("x" * 500).split("/")[0]) <= 48


def test_a_name_that_survives_nothing_is_none_not_a_placeholder():
    """Returning None makes the caller DROP the folder.

    Substituting "Uncategorized" would invent a destination for files whose
    proposed destination was just rejected -- turning a refused answer into a
    move nobody asked for.
    """
    assert sanitize_folder_path("///") is None
    assert sanitize_folder_path("<<<>>>") is None


# ── the assembled destination still passes the move gate ────────────────────


def test_nested_destination_stays_inside_the_root(tmp_path):
    """The taxonomy is only half the defence; validate_move is the other half."""
    safe = sanitize_folder_path("AI/Computer Vision")
    dst = tmp_path
    for segment in safe.split("/"):
        dst = dst / segment
    src = tmp_path / "yolo.pdf"
    assert validate_move(tmp_path, src, dst / "yolo.pdf", {str(Path(src).resolve()).lower()}) in (
        None, "source was not part of the scanned file set",
    )


def test_move_out_of_root_is_still_refused(tmp_path):
    src = tmp_path / "a.pdf"
    outside = tmp_path.parent / "elsewhere" / "a.pdf"
    assert validate_move(tmp_path, src, outside, None) == (
        "destination is outside the selected folder"
    )
