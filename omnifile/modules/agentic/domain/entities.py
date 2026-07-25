"""Domain entities for the folder-organization agent.

Plain data — no I/O, no LangGraph, no LLM. These are the values that flow
between the graph nodes and across the public port (see contracts/).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FileProfile:
    """What the agent knows about one file, used to classify it.

    ``job_id``/``source_kind`` extend the design's FileProfile to fit the current
    codebase: job_id maps the file back to its metadata row (and is what Phase 7's
    path update keys on), and source_kind lets images be grouped as such.
    """

    path: Path
    name: str
    extension: str
    size_bytes: int
    indexed: bool                       # was it found in MetadataDB?
    job_id: str | None = None
    title: str | None = None            # from metadata (inferred)
    summary: str | None = None
    language: str | None = None
    author: str | None = None           # from metadata (inferred), when available
    page_count: int | None = None       # from metadata (inferred), when available
    topic_hint: str | None = None       # optional, from retrieval clustering
    source_kind: str = "text"           # "text" | "image"


@dataclass
class Move:
    """One concrete file move. ``status`` tracks execution outcome."""

    src: Path
    dst: Path
    reason: str
    status: str = "pending"             # pending | done | skipped | failed
    error: str | None = None
    job_id: str | None = None           # so execute can update metadata.path (Phase 7)


@dataclass
class SchemeFolder:
    """One target subfolder in the proposed organization, with its members."""

    name: str
    rationale: str
    file_paths: list[Path] = field(default_factory=list)


@dataclass
class Plan:
    """A dry-run result: the proposed organization and the moves it implies.

    Produced without touching the filesystem; execution is a separate step.
    """

    folder: Path
    goal: str | None
    profiles: list[FileProfile] = field(default_factory=list)
    scheme: list[SchemeFolder] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Internal handle: the LangGraph thread this plan paused on, so execute()
    # can resume the same run. Not part of the plan's data; ignore when reading.
    thread_id: str | None = None


@dataclass
class ApprovalDecision:
    """The human's verdict on a plan. ``feedback`` steers a re-proposal."""

    status: str                         # "approved" | "edit" | "rejected"
    feedback: str | None = None


@dataclass
class ExecutionReport:
    """The outcome of executing an approved plan, with the undo journal."""

    moved: list[Move] = field(default_factory=list)
    skipped: list[Move] = field(default_factory=list)
    failed: list[Move] = field(default_factory=list)
    undo_journal: list[Move] = field(default_factory=list)
    summary: str = ""
