# Folder-Organization Agent — Design Plan (LangGraph)

**Status:** **Implemented and tested.** This began as a design plan, but the
design below has been built: `omnifile/modules/agentic/` contains the full
LangGraph workflow (all seven nodes, the human-approval interrupt, journaled
undo), covered by `tests/unit/test_organization_agent.py` (graph/node logic,
no DB required) and `tests/unit/test_organization_agent_e2e.py` (plan →
approve → execute → undo against a real filesystem). Read this document as
the architecture and rationale; read the code as the source of truth where
the two ever disagree. See also
[organization_agent_how_it_works.md](organization_agent_how_it_works.md).
**Scope:** An agent that organizes a folder of files into a sensible structure, built on **LangGraph**, reusing OmniFile's existing components (LLM, retrieval, metadata) as tools.
**Companion:** [organization_agent_interfaces.md](organization_agent_interfaces.md) — proposed ports, state schema, file layout, and required outside-module changes.

> Read this file for the *why* and the *shape* of the workflow. Read the companion for the *contracts* and the *exact files*.

---

## 1. What we are building

A user points the agent at a folder (e.g. a messy `Downloads/` or `Desktop/`). The agent:

1. **Scans** the folder (filesystem only — it does not index).
2. **Profiles** each file — reusing what OmniFile already knows (indexed metadata: title, summary, type, language) and, where useful, semantic grouping via the existing **Retrieval** component.
3. **Proposes** an organization scheme (a taxonomy of subfolders + which file goes where), produced by the LLM reasoning over the profiles.
4. **Waits for human approval** — because moving files is irreversible. This is a hard gate.
5. **Executes** the approved moves, journaling each one so the whole operation can be **undone**.
6. **Reports** what it did.

The agent honors the constraints already written in [`docs/components/agentic.md`](../components/agentic.md):

- It does **not** index or retrieve data directly — it calls OmniFile components **as tools**.
- All knowledge access goes **through Retrieval**.
- It is **AI-provider-agnostic** — it uses the existing `LLMClient` port, never a raw provider SDK.
- It is **extensible through tools and adapters**.

---

## 2. Why LangGraph (and not a plain loop)

Folder organization is a **stateful, multi-step workflow with a human checkpoint and branching**. That is exactly what LangGraph is for:

| Need | LangGraph feature we use |
|---|---|
| Multi-step flow (scan → profile → propose → approve → execute) | `StateGraph` with typed state |
| "Propose, then let the human approve/edit/reject" | `interrupt()` + a **checkpointer** (pause and resume the graph) |
| Branch on the human's decision | **conditional edges** |
| Re-propose after "edit with feedback" | a loop edge back to the propose node |
| Resume a long/interrupted run safely | checkpointer persistence (resume from the last node) |
| Auditable execution | state carries an `execution_log` and per-step status |

A hand-rolled loop could do this, but it would re-implement pause/resume, branching, and checkpointing that LangGraph gives us for free — and LangGraph's interrupt model is the clean way to build the human-approval gate.

**Design decision — nodes call `LLMClient` directly, not a LangChain chat model.** LangGraph nodes are plain functions; they do not require a LangChain model object. To keep the "AI-provider-agnostic" constraint, the reasoning nodes call the existing `LLMClient.generate(messages)` (Groq/Ollama today) rather than introducing a second LLM abstraction. See §7.

---

## 3. The graph

### 3.1 State (conceptual — full schema in the companion)

A single typed dict flows through every node:

```
goal, folder_path, recursive,
discovered_files[],            # from scan
file_profiles[],               # metadata + summary + type per file
proposed_scheme,               # taxonomy the LLM proposed
proposed_moves[],              # concrete (src -> dst) operations
approval{status, feedback},    # human decision
execution_log[], undo_journal[],
errors[], messages[]
```

### 3.2 Nodes and edges

```mermaid
stateDiagram-v2
    [*] --> scan_folder
    scan_folder --> profile_files
    profile_files --> propose_scheme
    propose_scheme --> plan_moves
    plan_moves --> human_approval

    human_approval --> execute_moves: approved
    human_approval --> propose_scheme: edit (with feedback)
    human_approval --> [*]: rejected / cancelled

    execute_moves --> summarize
    summarize --> [*]

    scan_folder --> summarize: empty / error
    plan_moves --> human_approval: (collisions flagged, not fatal)
    execute_moves --> summarize: partial failure (journaled)
```

**Node responsibilities:**

1. **`scan_folder`** — walk the target folder, list files (and optionally subfolders). Filesystem only. Produces `discovered_files`. If empty → jump to `summarize`.
2. **`profile_files`** — for each file, build a profile: look it up in **MetadataDB** (title, summary, page_count, language, extension); if it is not indexed, fall back to a lightweight profile (name, extension, size) and flag it. Optionally cluster semantically using **Retrieval**. Produces `file_profiles`. *No LLM call here — cheap and deterministic.*
3. **`propose_scheme`** — the one heavy reasoning step. Feeds the profiles to the LLM (via `LLMClient`) with a structured prompt asking for a taxonomy: a set of target subfolders, a one-line rationale each, and an assignment of every file to exactly one folder. Output is parsed into `proposed_scheme`. On "edit", the human's `feedback` is included so the model revises.
4. **`plan_moves`** — turn the scheme into concrete `(src, dst)` moves. Resolves collisions (two files → same target name), skips no-ops, validates that every destination stays **inside** the target folder. Flags issues but does not execute.
5. **`human_approval`** — **the safety gate.** The graph `interrupt()`s here, surfacing the proposed moves + rationale + any collision warnings. The caller (UI/CLI) resumes the graph with a decision: `approved` / `edit(feedback)` / `rejected`.
6. **`execute_moves`** — apply the approved moves via the `IFileOps` tool, appending each to `undo_journal` **before** performing it. Never deletes, never overwrites. Records success/failure per move; a failure is journaled and the run continues (best-effort), not aborted mid-way.
7. **`summarize`** — produce a human-readable report: what moved, what was skipped, what failed, and how to undo.

---

## 4. Tools (the agent's hands)

Each capability is a **tool behind a port** (honoring "extensible through tools and adapters"). The existing stubs (`tools/tool_registry.py`, `tools/file_open_tool.py`) become real.

| Tool | Reads/Writes | Backed by |
|---|---|---|
| `ScanFolderTool` | reads filesystem | stdlib `os`/`pathlib` |
| `ProfileFileTool` | reads metadata + retrieval | **MetadataDB** + **HybridSearchService** (reused) |
| `MoveFileTool` | **writes filesystem** (move only) | `IFileOps` adapter (journaled) |
| `FileOpenTool` (exists as stub) | reads a file (inspect) | OS default handler |
| `UndoTool` | **writes filesystem** (reverse journal) | `IFileOps` |

The write tools (`MoveFileTool`, `UndoTool`) are the only ones that mutate anything, and they only run **after** `human_approval`.

---

## 5. Safety model (this is the most important section)

Organizing folders **moves real files** — irreversible if done wrong. The design is defensive by default:

1. **Propose-then-approve.** No file is touched until a human approves the concrete move list. The `human_approval` interrupt is not optional or skippable.
2. **Move, never delete; never overwrite.** Collisions are resolved by renaming (`report (2).pdf`) or skipping — never by clobbering an existing file.
3. **Journaled + undoable.** Every executed move is recorded (`src → dst`) before it happens. `UndoTool` replays the journal in reverse to restore the original layout.
4. **Scope confinement.** Every destination must resolve to a path **inside** the target folder. The agent cannot move a file to another drive, a system folder, or outside the scope — validated in `plan_moves`.
5. **Dry-run first.** The default entry point returns the *plan* without executing; execution is a separate, explicitly-approved step.
6. **Resumable.** With a checkpointer, an interrupted run (crash, closed tab) resumes from the last completed node instead of re-doing moves.
7. **Metadata consistency.** A move changes a file's path, so the indexed `metadata.path` goes stale. After execution the agent updates the path in MetadataDB (or flags the files for re-index). See the companion's "outside-module changes."

---

## 6. How it plugs into OmniFile

```mermaid
graph TD
    UI["e2e UI / CLI"] --> AG["OrganizationAgent (IOrganizationAgent)"]
    AG --> G["LangGraph StateGraph"]
    G --> N1["scan_folder"] --> N2["profile_files"]
    N2 -->|reads| MD["MetadataDB (reused)"]
    N2 -->|semantic grouping| RET["HybridSearchService (reused)"]
    G --> N3["propose_scheme"] -->|reasoning| LLM["LLMClient (reused, provider-agnostic)"]
    G --> N4["plan_moves"] --> N5["human_approval (interrupt)"]
    N5 --> N6["execute_moves"] -->|move/undo| FO["IFileOps (new adapter)"]
    N6 --> N7["summarize"]

    style AG fill:#e8f0fe,stroke:#1f6feb
    style FO fill:#fff4d6,stroke:#c90
    style MD fill:#e8f5e9,stroke:#2e7d32
    style RET fill:#e8f5e9,stroke:#2e7d32
    style LLM fill:#e8f5e9,stroke:#2e7d32
```

Green = existing components reused unchanged. Yellow = the one genuinely new adapter (filesystem move/undo). Blue = the agent's public port.

---

## 7. Key design decisions (with rationale)

1. **LangGraph for orchestration** — the workflow is stateful + branching + needs a human checkpoint; LangGraph's interrupt/checkpoint model fits exactly (§2).
2. **Nodes call `LLMClient`, not a LangChain model** — preserves the AI-provider-agnostic constraint and avoids a second LLM stack. LangGraph does not require LangChain models.
3. **Only one LLM node (`propose_scheme`)** — scanning, profiling, planning, and executing are deterministic. Keeping the LLM to the one genuinely-reasoning step makes the agent cheap, fast, and testable, and shrinks the surface where it can go wrong.
4. **Filesystem behind `IFileOps`** — a port with a real adapter (`LocalFileOps`) and an in-memory fake for tests. Moves are testable without touching a real disk, and the move/undo/collision logic is unit-tested in isolation.
5. **Reuse MetadataDB + Retrieval as read-only tools** — the agent never re-implements indexing or search (matches the agentic constraints). It profiles files from what OmniFile already extracted.
6. **Human approval as a first-class graph state, not a callback** — using LangGraph `interrupt()` means the pause is durable (survives a restart via the checkpointer) rather than a fragile in-memory prompt.

---

## 8. Files to create (all new — see companion for details)

```
omnifile/modules/agentic/
├── contracts/
│   ├── organization_agent.py     IOrganizationAgent (public port)
│   ├── file_ops.py               IFileOps (move / undo / exists)
│   └── tool.py                   ITool + registry protocol
├── domain/
│   ├── state.py                  OrganizationState (graph state)
│   └── entities.py               FileProfile, Scheme, Move, Plan, ApprovalDecision
├── application/
│   ├── organization_graph.py     builds the LangGraph StateGraph
│   ├── nodes.py                  the 7 node functions
│   └── factory.py                composition root (wires LLM, MetadataDB, Retrieval, FileOps)
├── tools/
│   ├── tool_registry.py          [FILL STUB] registry of tools
│   ├── file_open_tool.py         [FILL STUB] read-only inspect
│   ├── scan_folder_tool.py       list files
│   ├── profile_tool.py           metadata + retrieval profiling
│   └── move_tool.py              journaled move + undo
└── infrastructure/
    └── local_file_ops.py         real filesystem IFileOps adapter

omnifile/config/agent.py          AgentConfig (model, dry_run default, max files, checkpointer)
tests/unit/test_organization_agent.py
tests/unit/test_file_ops.py
tests/integration/test_organization_agent_e2e.py
docs/agentic/organization_agent_plan.md          (this file)
docs/agentic/organization_agent_interfaces.md     (companion)
```

Plus one **outside-module** change (flagged, not decided here): MetadataDB currently has no "list files in a folder" method, and a move makes `metadata.path` stale — see the companion §"Required changes outside the agentic module."

---

## 9. Implementation roadmap (phased)

| Phase | Deliverable | Depends on |
|---|---|---|
| **0** | Ports + state + entities (contracts only, no logic) | — |
| **1** | `IFileOps` + `LocalFileOps` + in-memory fake + move/undo/collision unit tests | 0 |
| **2** | Deterministic nodes: `scan_folder`, `profile_files`, `plan_moves` (no LLM) + tests with fakes | 0, 1 |
| **3** | `propose_scheme` node over `LLMClient` + structured-output parsing + tests with a fake LLM | 0 |
| **4** | Assemble the LangGraph graph + conditional edges + `human_approval` interrupt + checkpointer | 2, 3 |
| **5** | `IOrganizationAgent` public port + factory (dry-run `plan()` and `execute()`) | 4 |
| **6** | UI/CLI surface (a new "Organize" view or a script) — thin client over the port | 5 |
| **7** | Metadata-consistency: update `metadata.path` after moves (outside-module change) | 5 |

Each phase is independently testable; phases 1–3 need no LLM and no graph.

---

## 10. Risks and open questions

- **Irreversible moves** — mitigated by approval + journal + undo + scope confinement (§5), but the risk is inherent; the approval gate must never be bypassable.
- **LLM proposes a bad taxonomy** — mitigated by human approval and "edit with feedback" loop; the agent proposes, the human disposes.
- **Un-indexed files** — the agent can only deeply understand files OmniFile has indexed. For un-indexed files it falls back to name/extension, or we optionally trigger indexing first (open question: auto-index vs. organize-by-metadata-only).
- **Metadata drift after moves** — needs the outside-module path update (Phase 7); until then, search results could point at old paths.
- **Checkpointer backend** — MemorySaver (simple, non-durable) vs. a Postgres checkpointer (durable, reuses our DB). Recommend MemorySaver for v1, Postgres later.
- **Scale** — thousands of files in one folder: the profile/propose steps need batching and a file cap (`AgentConfig.max_files`).
- **Concurrency with indexing** — organizing while an indexing run touches the same folder; the agent should refuse to run on a folder with active indexing jobs.

---

## 11. Recommendation

Build the agent as a **LangGraph state machine with a mandatory human-approval interrupt**, reusing `LLMClient` (provider-agnostic reasoning), `MetadataDB` + `HybridSearchService` (read-only profiling), and a new journaled `IFileOps` adapter for the only mutating step. Keep the LLM to the single `propose_scheme` node; make everything else deterministic and unit-tested behind ports. Ship **dry-run/plan first**, execution second, undo always available.

This matches every constraint already written for the agentic component, adds exactly one new mutating capability (filesystem move) — fully guarded — and reuses the rest of OmniFile unchanged.
