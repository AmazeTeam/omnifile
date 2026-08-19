"""OrganizationState: the typed dict LangGraph threads through every node."""
from __future__ import annotations

from typing import TypedDict

from omnifile.modules.agentic.domain.entities import (
    FileProfile,
    Move,
    SchemeFolder,
)


class OrganizationState(TypedDict, total=False):
    """One run's state. ``total=False`` so nodes fill their slice incrementally."""

    goal: str | None
    folder_path: str
    recursive: bool

    discovered_files: list[str]         # scan_folder
    existing_folders: list[str]         # scan_folder — the user's own structure
    file_profiles: list[FileProfile]    # profile_files
    scheme: list[SchemeFolder]          # propose_scheme
    moves: list[Move]                   # plan_moves — what will actually happen
    review: list[Move]                  # plan_moves — deliberately NOT moved
    warnings: list[str]
    llm_metrics: dict                   # propose_scheme — counts only, no content

    approval: dict                      # {status, feedback} — set on resume
    execution_log: list[str]
    undo_journal: list[Move]
    errors: list[str]
    messages: list[dict]                # LLM message history for propose_scheme
