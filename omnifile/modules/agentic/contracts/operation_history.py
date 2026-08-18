"""IOperationHistory: the durable record of what an organization run moved.

Separate port from IFileOps on purpose. IFileOps is the capability to change
the disk; this is the capability to remember that the disk was changed. Keeping
them apart is what lets the history be absent (desktop with no database
reachable) without disabling the moves themselves, and lets the moves be faked
in tests without also faking a database.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from omnifile.modules.agentic.domain.entities import Move


class IOperationHistory(ABC):
    """Record executed moves so a past run stays undoable across restarts."""

    @abstractmethod
    def record_run(self, run_id: str, root_path: str, moves: list[Move]) -> None:
        """Persist the moves a run actually performed.

        Called AFTER the moves succeed, with only the successful ones. A move
        that failed did not happen and must never appear in a journal that undo
        will later replay -- replaying it would move a file that was never
        moved, in the wrong direction.
        """

    @abstractmethod
    def get_run(self, run_id: str) -> list[Move]:
        """The recorded moves for a run, in the order they were performed.

        Returns ``[]`` for an unknown run, or one already undone -- both mean
        "nothing to reverse", and the caller does not benefit from telling them
        apart.
        """

    @abstractmethod
    def mark_undone(self, run_id: str) -> None:
        """Mark a run reversed, so it cannot be undone a second time.

        Undoing twice is not a second undo: it replays the same moves in the
        same direction again, which is a fresh mistake rather than a correction.
        """

    @abstractmethod
    def recent_runs(self, root_path: str, limit: int = 10) -> list[dict]:
        """Most recent runs under ``root_path``, newest first."""
