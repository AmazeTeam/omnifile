"""IOrganizationAgent: the stable public port for folder organization.

``plan()`` and ``execute()`` are separate calls by design, so the human-approval
gate lives between them and cannot be skipped (see the design doc, §5).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from omnifile.modules.agentic.domain.entities import (
    ApprovalDecision,
    ExecutionReport,
    Plan,
)


class IOrganizationAgent(ABC):
    """Dry-run a folder organization, then execute an approved plan (undoable)."""

    @abstractmethod
    def plan(
        self, folder: Path, goal: str | None = None, recursive: bool | None = None
    ) -> Plan:
        """Scan → profile → propose → concrete moves. Moves NOTHING.

        ``recursive=None`` defers to AgentConfig rather than forcing a value,
        so a caller that has no opinion gets the configured default instead of
        silently overriding it with False.
        """

    @abstractmethod
    def execute(self, plan: Plan, decision: ApprovalDecision) -> ExecutionReport:
        """Apply an APPROVED plan (or re-propose on 'edit'). Journaled + undoable."""

    @abstractmethod
    def undo(self, report: ExecutionReport) -> ExecutionReport:
        """Reverse a previous execution using its journal."""
