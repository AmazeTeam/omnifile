"""Deterministic validation of every file operation before it touches disk.

The organization agent asks an LLM where files should go, and that LLM has read
the files -- including any instructions an attacker wrote inside them. So the
proposal is untrusted output derived from untrusted input, and the fact that a
path appears in a plan proves nothing about whether it is safe to act on.

This module is the gate that does prove it. It is pure and deterministic on
purpose: the same checks give the same answer regardless of what the model was
told, which is exactly the property that makes injection unable to authorise a
move. Nothing here consults the model, the plan's rationale, or any state the
model could have influenced.

The rule it enforces: a move may only take a file that the scan actually found,
and may only place it somewhere still inside the folder the user selected.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

# Characters Windows forbids in a path component, plus control characters. The
# forward/backslashes are in here deliberately: sanitize_segment() is only ever
# handed ONE component, so a separator arriving inside it means the splitting in
# sanitize_folder_path() has already happened and this one is a smuggled extra.
#
# The control range covers C0 *and* C1 (\x7f-\x9f), which matter for a different
# reason than the path characters: a folder name is chosen by the model and
# reaches two interpreting sinks -- the filesystem, and the log line
# execute_moves writes for every move. A newline there forges a second log
# entry, ESC sequences recolour or retitle an operator's terminal, and NUL is
# rejected outright by PostgreSQL text columns (a hazard this codebase has hit
# before). None are legitimate in a folder name, so they are removed once here
# rather than escaped again at every sink.
_INVALID_SEGMENT_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f-\x9f]')

# Device names Windows reserves at every directory level, with or without an
# extension: "CON", "con.txt" and "NUL" are all unopenable. A model asked for a
# folder name has no reason to produce one, but "no reason to" is not a check --
# creating one raises an OSError mid-run, after earlier moves already happened.
_RESERVED_WINDOWS_NAMES = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{n}" for n in range(1, 10)}
    | {f"lpt{n}" for n in range(1, 10)}
)

# Long enough for any real category name, short enough that root + taxonomy +
# filename stays clear of Windows' 260-character MAX_PATH. A move that only
# fails at execute() time is a failure the user already approved.
_MAX_SEGMENT_LENGTH = 48


def sanitize_segment(name: str) -> str | None:
    """One safe path component, or ``None`` when nothing usable survives.

    Returning ``None`` rather than a placeholder matters: the caller drops the
    component instead of inventing an ``Uncategorized`` level nobody asked for,
    so a partly-unusable taxonomy degrades to a shallower real one rather than a
    deeper fake one.
    """
    cleaned = _INVALID_SEGMENT_CHARS.sub(" ", (name or "").strip())
    # Collapse the runs the substitution above can leave behind, so
    # "Deep<<>>Learning" becomes "Deep Learning" and not "Deep    Learning".
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # Trailing dots and spaces are silently stripped by the Windows API itself,
    # which means "Reports." and "Reports" are the same directory while
    # comparing unequal as strings -- exactly the mismatch that makes a
    # collision check pass and the move then land somewhere unexpected.
    cleaned = cleaned.strip(". ")
    if not cleaned:
        return None
    # "." and ".." never reach here (strip removed them), but a component that
    # was ONLY dots would now be empty, so this is about explicit rejection of
    # anything still traversal-shaped after cleaning.
    if cleaned in {".", ".."}:
        return None
    if cleaned.split(".")[0].lower() in _RESERVED_WINDOWS_NAMES:
        return None
    return cleaned[:_MAX_SEGMENT_LENGTH].strip(". ") or None


def sanitize_folder_path(name: str, max_depth: int = 3) -> str | None:
    """A safe *relative* folder path from an untrusted taxonomy name.

    The organization agent proposes hierarchical destinations like
    ``"AI/Computer Vision"``, so unlike a single folder name this has to accept
    separators -- which is precisely what made the old single-segment version
    safe. The safety is re-established a different way: the string is split on
    both separators, every component is validated in isolation, and the result
    is rebuilt from the survivors. A component can therefore never *contain* a
    separator, and nothing that was not spelled as a component can become one.

    Absolute paths are refused outright rather than relativised. A model
    answering ``"C:/Windows/System32"`` or ``"/etc"`` is not proposing a
    category, and quietly reinterpreting it as ``Windows/System32`` under the
    user's folder would turn a nonsense answer into a plausible-looking move.

    ``plan_moves`` still validates the assembled destination through
    ``validate_move``; this function narrows what can be *expressed*, which is
    the cheaper half of the same defence.
    """
    raw = (name or "").strip()
    if not raw:
        return None
    # Drive-relative ("C:foo"), drive-absolute ("C:\\foo"), UNC ("\\\\host") and
    # POSIX-absolute ("/etc") forms, all rejected before splitting so the
    # rejection is on how it was written, not on what survived cleaning.
    if raw.startswith(("/", "\\")) or re.match(r"^[a-zA-Z]:", raw):
        return None

    segments: list[str] = []
    for part in re.split(r"[/\\]+", raw):
        stripped = part.strip()
        if not stripped:
            continue  # collapsed separator ("AI//ML"), not a level
        # A traversal component anywhere rejects the WHOLE name rather than
        # being dropped from it. Stripping it would silently rewrite
        # "AI/../../etc" into "AI/etc" -- a different, plausible-looking
        # destination the model never proposed. This matches validate_move,
        # which refuses any path containing '..' outright; the two gates
        # disagreeing about what traversal means is exactly how something slips
        # between them.
        if stripped in {".", ".."}:
            return None
        segment = sanitize_segment(stripped)
        if segment is None:
            continue
        segments.append(segment)
        if len(segments) >= max_depth:
            break  # deeper than the taxonomy allows -- truncate, don't reject
    if not segments:
        return None
    return "/".join(segments)


def canonical(path: "Path | str") -> str:
    """A comparable absolute path key: symlinks resolved, case normalised.

    ``resolve()`` is what defeats traversal and symlink escapes -- ``root/../..
    /etc`` and a symlink pointing outside both collapse to their real location
    here, so the containment check below sees where the path truly leads rather
    than how it was spelled. ``normcase`` matters on Windows, where ``C:\\Docs``
    and ``c:\\docs`` are the same directory and a case-sensitive comparison
    would call an in-scope path out-of-scope.
    """
    return os.path.normcase(str(Path(path).resolve()))


def is_within(root: "Path | str", candidate: "Path | str") -> bool:
    """True when ``candidate`` resolves to ``root`` or somewhere beneath it.

    Compared as canonical path *segments*, not string prefixes: a plain
    ``startswith`` would accept ``/home/user/docs-evil`` as living inside
    ``/home/user/docs``, since one really is a prefix of the other.
    """
    root_parts = Path(canonical(root)).parts
    candidate_parts = Path(canonical(candidate)).parts
    return candidate_parts[: len(root_parts)] == root_parts


@dataclass(frozen=True)
class Rejection:
    """A move the gate refused, and the reason, for surfacing to the user."""

    src: Path
    dst: Path
    reason: str


def validate_move(
    root: "Path | str",
    src: "Path | str",
    dst: "Path | str",
    allowed_sources: "set[str] | None" = None,
) -> str | None:
    """The reason this move is unsafe, or ``None`` when it passes every check.

    ``allowed_sources`` holds canonical paths from the scan. Requiring
    membership is the check that stops a plan from reaching a file the user
    never offered -- containment alone would happily move ``root/.ssh/id_rsa``
    around, since that is technically inside the folder.
    """
    src_path, dst_path = Path(src), Path(dst)

    # Checked before resolution, because resolve() silently normalises these
    # away -- by the time a path is canonical, the evidence that it was written
    # as traversal is gone, and a plan spelling a destination "../../Windows"
    # is worth refusing outright rather than quietly reinterpreting.
    if ".." in dst_path.parts or ".." in src_path.parts:
        return "path contains a parent-directory traversal ('..')"

    if not is_within(root, src_path):
        return "source is outside the selected folder"
    if not is_within(root, dst_path):
        return "destination is outside the selected folder"

    if allowed_sources is not None and canonical(src_path) not in allowed_sources:
        return "source was not part of the scanned file set"

    if canonical(src_path) == canonical(dst_path):
        return "source and destination are the same file"

    return None
