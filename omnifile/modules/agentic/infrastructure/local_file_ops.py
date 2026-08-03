"""Real filesystem implementation of IFileOps.

The one audited place that moves a user's files. Safe by construction: it
refuses to overwrite, and resolves collisions to a unique sibling name.
"""
from __future__ import annotations

import logging
import shutil
import uuid
from pathlib import Path

from omnifile.modules.agentic.contracts.file_ops import IFileOps

logger = logging.getLogger(__name__)


class LocalFileOps(IFileOps):
    """Move files on the local disk, never overwriting or deleting."""

    def exists(self, path: Path) -> bool:
        return Path(path).exists()

    def ensure_dir(self, path: Path) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)

    def unique_destination(self, dst: Path) -> Path:
        dst = Path(dst)
        if not dst.exists():
            return dst
        stem, suffix, parent = dst.stem, dst.suffix, dst.parent
        counter = 2
        while True:
            candidate = parent / f"{stem} ({counter}){suffix}"
            if not candidate.exists():
                return candidate
            counter += 1

    def move(self, src: Path, dst: Path) -> None:
        src, dst = Path(src), Path(dst)
        if not src.exists():
            raise FileNotFoundError(f"Source does not exist: {src}")
        if dst.exists():
            # Callers resolve collisions via unique_destination() first; refusing
            # here is the last-line guarantee that a move never clobbers data.
            raise FileExistsError(f"Refusing to overwrite existing file: {dst}")
        self.ensure_dir(dst.parent)
        shutil.move(str(src), str(dst))
        logger.info("Moved %s -> %s", src, dst)

    def is_writable(self, directory: Path) -> bool:
        directory = Path(directory)
        if not directory.is_dir():
            return False
        probe = directory / f".omnifile_write_probe_{uuid.uuid4().hex}"
        try:
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return True
        except OSError:
            # Access denied / read-only / controlled-folder-access, etc.
            return False

    def remove_empty_dir(self, directory: Path) -> bool:
        directory = Path(directory)
        try:
            # rmdir refuses a non-empty directory itself, so the emptiness
            # check and the removal are one atomic step -- testing first and
            # deleting after would race with anything writing into it.
            directory.rmdir()
        except OSError:
            # Not empty, not a directory, gone already, or in use. All of them
            # mean the same thing here: leave it alone.
            return False
        logger.info("Removed empty folder %s", directory)
        return True
