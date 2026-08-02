"""IFileOps: the agent's only filesystem-mutating capability.

Kept behind a port so the move/undo/collision logic is tested against an
in-memory fake, and so the real adapter is the single audited place that
touches a user's disk.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class IFileOps(ABC):
    """Move files safely: never overwrite, never delete."""

    @abstractmethod
    def exists(self, path: Path) -> bool:
        """True if ``path`` currently exists."""

    @abstractmethod
    def ensure_dir(self, path: Path) -> None:
        """Create ``path`` as a directory (and parents) if it does not exist."""

    @abstractmethod
    def unique_destination(self, dst: Path) -> Path:
        """Return ``dst``, or a non-colliding sibling (``name (2).ext``) if taken."""

    @abstractmethod
    def move(self, src: Path, dst: Path) -> None:
        """Move ``src`` to ``dst``. Must refuse to overwrite an existing ``dst``."""

    @abstractmethod
    def is_writable(self, directory: Path) -> bool:
        """True if new files/folders can be created inside ``directory``.

        Used at plan time to warn *before* approval when the target folder is
        read-only, instead of failing every move after the user approves.
        """

    @abstractmethod
    def remove_empty_dir(self, directory: Path) -> bool:
        """Remove ``directory`` only if it is empty. Returns whether it was.

        The one deletion this port allows, and deliberately the narrowest one:
        undo restores every file to where it came from, which leaves the
        folders execution created standing empty. Without this, "undo" gives
        back the files but not the original layout. Anything holding a file --
        including one the user added after the move -- is left alone.
        """
