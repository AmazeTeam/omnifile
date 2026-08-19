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
    # Where the file already lives, relative to the organized root ("Work/2024"),
    # or None for a file loose at the root. Two uses, both about NOT moving
    # things: it is how a file already in the right place is recognised, and it
    # is the vocabulary that makes the model reuse "Papers" instead of coining
    # "Research Articles" next to it.
    parent_folder: str | None = None


@dataclass
class Move:
    """One concrete file move. ``status`` tracks execution outcome."""

    src: Path
    dst: Path
    reason: str
    status: str = "pending"             # pending | done | skipped | failed | review
    error: str | None = None
    job_id: str | None = None           # so execute can update metadata.path (Phase 7)
    # The proposed category and how sure the classifier was. Carried on the move
    # rather than looked up from the scheme so the approval payload, the
    # execution journal and the persisted history all describe a move without
    # needing the scheme that produced it -- which is gone by undo time.
    category: str | None = None
    confidence: str = "high"            # high | medium | low | unknown


@dataclass
class SchemeFolder:
    """One target subfolder in the proposed organization, with its members.

    ``name`` is a *relative path*, not a single component: ``"AI/Computer
    Vision"`` is one SchemeFolder, not two nested ones. Keeping the scheme flat
    while the destination is nested means plan_moves still validates one
    concrete path per file (see domain/path_safety.sanitize_folder_path), and
    the tree the UI draws stays a pure view over that flat list rather than a
    second source of truth about where files are going.
    """

    name: str
    rationale: str
    file_paths: list[Path] = field(default_factory=list)
    # How well the evidence actually supported this grouping. "low"/"unknown"
    # files are surfaced as needing review and are NOT moved: a confident-looking
    # move built on a filename guess is the failure mode worth designing against.
    confidence: str = "high"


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
    # Files deliberately left alone, each with the reason. Two causes: the file
    # is already correctly filed (its folder matches the proposal), or the
    # classification was too weak to act on. Reported rather than silently
    # dropped -- "we looked at 400 files and are moving 40" is a materially
    # different statement from "we found 40 files".
    review: list[Move] = field(default_factory=list)
    # Counts only -- LLM calls, retries, batch splits, token totals, duration.
    # Deliberately carries no filenames and no document text, so it is safe to
    # log and to persist. Empty when no LLM ran.
    metrics: dict = field(default_factory=dict)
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
    # Identifies this execution in the persisted history, so undo can be
    # replayed from the database after the process that planned it is gone.
    # The in-memory ``undo_journal`` above stays the fast path; run_id is the
    # one that survives a restart.
    run_id: str | None = None
