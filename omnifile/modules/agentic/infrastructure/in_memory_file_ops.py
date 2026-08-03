"""In-memory IFileOps: a virtual filesystem for testing nodes without a disk.

Tracks which paths "exist" and records moves, so plan_moves / execute_moves
logic (collisions, scope, journaling) is verified deterministically.
"""
from __future__ import annotations

from pathlib import Path

from omnifile.modules.agentic.contracts.file_ops import IFileOps


class InMemoryFileOps(IFileOps):
    """A real implementation of the port over an in-memory path set (not a mock)."""

    def __init__(self, existing: list[Path] | None = None, *, writable: bool = True) -> None:
        self.files: set[Path] = {Path(p) for p in (existing or [])}
        self.dirs: set[Path] = set()
        self.moves: list[tuple[Path, Path]] = []
        self.writable = writable

    def exists(self, path: Path) -> bool:
        path = Path(path)
        return path in self.files or path in self.dirs

    def ensure_dir(self, path: Path) -> None:
        self.dirs.add(Path(path))

    def unique_destination(self, dst: Path) -> Path:
        dst = Path(dst)
        if dst not in self.files:
            return dst
        counter = 2
        while True:
            candidate = dst.parent / f"{dst.stem} ({counter}){dst.suffix}"
            if candidate not in self.files:
                return candidate
            counter += 1

    def move(self, src: Path, dst: Path) -> None:
        src, dst = Path(src), Path(dst)
        if src not in self.files:
            raise FileNotFoundError(f"Source does not exist: {src}")
        if dst in self.files:
            raise FileExistsError(f"Refusing to overwrite existing file: {dst}")
        self.files.discard(src)
        self.files.add(dst)
        self.ensure_dir(dst.parent)
        self.moves.append((src, dst))

    def is_writable(self, directory: Path) -> bool:
        return self.writable

    def remove_empty_dir(self, directory: Path) -> bool:
        directory = Path(directory)
        if directory not in self.dirs:
            return False
        if any(f.parent == directory for f in self.files):
            return False
        self.dirs.discard(directory)
        return True
