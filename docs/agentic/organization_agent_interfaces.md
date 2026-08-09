# Folder-Organization Agent — Interfaces, State & File Layout

**Status:** **Implemented.** Every contract, entity, and file proposed below
now exists under `omnifile/modules/agentic/` — the shapes shipped essentially
as designed, so the code blocks below read as accurate summaries rather than
proposals (the `(proposed)` comments in them are historical). The module also
grew pieces this document never specified: `application/planner.py`,
`tools/file_open_tool.py`, and `tools/tool_registry.py`. Where this document
and the code disagree, **the code wins** — check the real file before relying
on a signature here.
**Companion to:** [organization_agent_plan.md](organization_agent_plan.md) (architecture, LangGraph flow, safety).

This file pins down the **contracts**, the **graph state**, the **exact files**, and the **changes required outside the agentic module** — so the team can review the seams before anything is written.

---

## 1. Public port (the stable surface)

Everything the UI/CLI depends on is this one interface. Its implementation may change freely.

```python
# contracts/organization_agent.py   (proposed)
class IOrganizationAgent(ABC):
    @abstractmethod
    def plan(self, folder: Path, goal: str | None = None,
             recursive: bool = False) -> "Plan":
        """Dry run: scan → profile → propose → concrete moves. Moves NOTHING."""

    @abstractmethod
    def execute(self, plan: "Plan", decision: "ApprovalDecision") -> "ExecutionReport":
        """Apply an APPROVED plan (or re-propose on 'edit'). Journaled + undoable."""

    @abstractmethod
    def undo(self, report: "ExecutionReport") -> "ExecutionReport":
        """Reverse a previous execution using its journal."""
```

`plan()` and `execute()` are deliberately **separate calls** so the human-approval gate lives between them and cannot be skipped.

---

## 2. Supporting ports

```python
# contracts/file_ops.py   (proposed) — the ONLY mutating dependency
class IFileOps(ABC):
    @abstractmethod
    def move(self, src: Path, dst: Path) -> None: ...      # never overwrites
    @abstractmethod
    def exists(self, path: Path) -> bool: ...
    @abstractmethod
    def ensure_dir(self, path: Path) -> None: ...
    @abstractmethod
    def unique_destination(self, dst: Path) -> Path: ...   # collision -> "name (2).pdf"

# contracts/tool.py   (proposed)
class ITool(ABC):
    name: str
    description: str
    @abstractmethod
    def run(self, **kwargs) -> Any: ...
```

`IFileOps` has two implementations: `LocalFileOps` (real disk) and an in-memory fake used by tests — so move/undo/collision logic is verified without touching a real filesystem.

---

## 3. Domain entities

```python
# domain/entities.py   (proposed)
@dataclass
class FileProfile:
    path: Path
    name: str
    extension: str
    size_bytes: int
    indexed: bool                       # was it found in MetadataDB?
    title: str | None = None            # from metadata (inferred)
    summary: str | None = None
    language: str | None = None
    topic_hint: str | None = None       # optional, from retrieval clustering

@dataclass
class Move:
    src: Path
    dst: Path
    reason: str
    status: str = "pending"             # pending | done | skipped | failed
    error: str | None = None

@dataclass
class SchemeFolder:
    name: str                           # target subfolder
    rationale: str
    file_paths: list[Path]

@dataclass
class Plan:
    folder: Path
    goal: str | None
    profiles: list[FileProfile]
    scheme: list[SchemeFolder]
    moves: list[Move]
    warnings: list[str]                 # collisions, un-indexed files, out-of-scope

@dataclass
class ApprovalDecision:
    status: str                         # "approved" | "edit" | "rejected"
    feedback: str | None = None         # used when status == "edit"

@dataclass
class ExecutionReport:
    moved: list[Move]
    skipped: list[Move]
    failed: list[Move]
    undo_journal: list[Move]
    summary: str
```

---

## 4. Graph state

```python
# domain/state.py   (proposed) — the dict LangGraph threads through nodes
class OrganizationState(TypedDict, total=False):
    goal: str | None
    folder_path: str
    recursive: bool

    discovered_files: list[str]         # scan_folder
    file_profiles: list[FileProfile]    # profile_files
    scheme: list[SchemeFolder]          # propose_scheme
    moves: list[Move]                   # plan_moves
    warnings: list[str]

    approval: dict                      # {status, feedback} — set on resume
    execution_log: list[str]
    undo_journal: list[Move]
    errors: list[str]
    messages: list[dict]                # LLM message history for propose_scheme
```

---

## 5. LangGraph assembly (shape only)

```python
# application/organization_graph.py   (proposed)
def build_graph(deps) -> "CompiledGraph":
    g = StateGraph(OrganizationState)
    g.add_node("scan_folder",   nodes.scan_folder(deps))
    g.add_node("profile_files", nodes.profile_files(deps))     # MetadataDB + Retrieval
    g.add_node("propose_scheme",nodes.propose_scheme(deps))    # LLMClient
    g.add_node("plan_moves",    nodes.plan_moves(deps))
    g.add_node("human_approval",nodes.human_approval(deps))    # interrupt() here
    g.add_node("execute_moves", nodes.execute_moves(deps))     # IFileOps
    g.add_node("summarize",     nodes.summarize(deps))

    g.set_entry_point("scan_folder")
    g.add_edge("scan_folder", "profile_files")
    g.add_edge("profile_files", "propose_scheme")
    g.add_edge("propose_scheme", "plan_moves")
    g.add_edge("plan_moves", "human_approval")
    g.add_conditional_edges("human_approval", route_on_decision, {
        "approved": "execute_moves",
        "edit":     "propose_scheme",
        "rejected": "summarize",
    })
    g.add_edge("execute_moves", "summarize")
    g.add_edge("summarize", END)
    return g.compile(checkpointer=deps.checkpointer)            # enables interrupt/resume
```

`deps` is a small struct from the factory holding the reused collaborators (below). Nodes are higher-order functions closed over `deps`, so they stay pure-ish and testable.

---

## 6. Composition root

```python
# application/factory.py   (proposed)
def build_organization_agent(
    worker_config, *, llm_client=None, metadata_db=None,
    search_service=None, file_ops=None, checkpointer=None,
) -> IOrganizationAgent:
    # Defaults wire the REAL reused components; tests inject fakes.
    llm_client     = llm_client     or build_llm_client()          # generation module
    metadata_db    = metadata_db    or PostgresMetadataDB(...)      # reused
    search_service = search_service or build_search_service(...)   # reused
    file_ops       = file_ops       or LocalFileOps()              # NEW adapter
    checkpointer   = checkpointer   or MemorySaver()
    ...
```

Every collaborator is injectable — the integration test runs the whole graph with a **fake LLM** (fixed scheme) and **real `LocalFileOps`** on a `tmp_path`.

---

## 7. Reused vs. new (at a glance)

| Component | Status | Role |
|---|---|---|
| `LLMClient` (generation) | **reused** | reasoning in `propose_scheme` (provider-agnostic) |
| `MetadataDB` | **reused (+1 method, see §8)** | file profiles |
| `HybridSearchService` | **reused** | optional semantic grouping |
| `langgraph` | **installed (1.2.4)** | orchestration |
| `IFileOps` / `LocalFileOps` | **new** | the only mutating capability |
| agentic ports/nodes/tools | **new / fill stubs** | the agent itself |

---

## 8. Required changes OUTSIDE the agentic module

These are flagged, **not decided or implemented here**. Each is minimal and justified.

### Change 1 — enumerate a folder's indexed files
**Why:** `MetadataDB` today exposes only `get_by_job_id` / `exists` — there is no way to list "all files under this folder." `profile_files` needs to map the scanned paths to their metadata.
**Options:**
- **(A, recommended)** Add `get_by_paths(paths: list[str]) -> list[MetadataRecord]` (batch lookup by path). Small, read-only, matches the existing batch pattern in `PostgresChunkStore.get_by_vector_ids`.
- ~~(B) The agent computes each file's `job_id` itself (it is `compute_file_hash(path)`) and calls `get_by_job_id` per file~~ — **no longer possible.** `job_id` stopped being derivable from a file at all once identity was decoupled from content (see `docs/CHANGELOG.md`); it's an opaque `uuid4` minted once and unrecoverable from path or bytes. A singular `MetadataDB.get_by_path(path_normalized) -> MetadataRecord | None` now exists (added for discovery's own change-detection funnel) — same idea as (A) but one lookup at a time, not batched. Batching it into `get_by_paths` for the agent's use case is still open.
**Owner:** metadata-storage team.

### Change 2 — keep `metadata.path` correct after a move
**Why:** moving a file changes its path; the indexed `metadata.path` (used by search "Open file" and citations) goes stale.
**Options:**
- **(A, recommended)** After execution, the agent calls a new `MetadataDB.update_path(job_id, new_path)` for each moved file. Cheap, keeps search correct.
- (B) Re-index the moved files (heavier).
- (C) Do nothing for v1 and document that paths can go stale until re-index (acceptable for a first cut).
**Owner:** metadata-storage team (small method) + agent (calls it).

Both changes are **additive** (new methods), touch no existing behavior, and can be deferred: the agent can ship read-only profiling + moves first, and wire path-consistency in Phase 7.

---

## 9. Testing surface

| Test | What it proves | Fakes used |
|---|---|---|
| `test_file_ops.py` | move never overwrites; collisions → unique name; undo restores | none (real `tmp_path`) |
| `test_organization_agent.py::nodes` | each node's logic (scan/profile/plan) | in-memory `IFileOps`, fake `MetadataDB` |
| `...::routing` | approved→execute, edit→propose, rejected→end | fake LLM |
| `...::propose_scheme` | LLM output parsed into a valid scheme; bad output degrades safely | fake `LLMClient` |
| `test_organization_agent_e2e.py` | full graph on a real temp folder; fake LLM proposes a fixed scheme; real moves; undo restores original layout | fake `LLMClient`, real `LocalFileOps` |

No test needs a live LLM or a real user desktop.

---

## 10. Summary

- **One public port** (`IOrganizationAgent`) with `plan()` / `execute()` / `undo()`, the approval gate wired between plan and execute.
- **One new mutating dependency** (`IFileOps`), fully journaled and undoable.
- **Everything else reused** (LLM, metadata, retrieval) behind existing ports.
- **Two small, additive outside-module methods** (batch metadata lookup, path update) — flagged, deferrable.
- **LangGraph** provides the state machine, branching, and the durable human-approval interrupt.
