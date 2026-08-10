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
from dataclasses import dataclass
from pathlib import Path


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
