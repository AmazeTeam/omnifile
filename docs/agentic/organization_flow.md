# How Organization Works

How OmniFile decides which folders your files belong in, what it uses to make
that decision, and what it does when the information it wants is missing.

This describes the code as it stands. File and symbol references are given so
each claim can be checked directly.

| Concern | Where |
| --- | --- |
| Graph assembly | `omnifile/modules/agentic/application/organization_graph.py` |
| Node implementations | `omnifile/modules/agentic/application/nodes.py` |
| Agent (plan / execute / undo) | `omnifile/modules/agentic/application/agent.py` |
| Wiring / dependencies | `omnifile/modules/agentic/application/factory.py` |
| State channels | `omnifile/modules/agentic/domain/state.py` |
| Public port | `omnifile/modules/agentic/contracts/organization_agent.py` |
| HTTP surface (desktop) | `omnifile/apps/api/routes/organize.py` |

---

## 1. The shape of it

Organization is a **LangGraph `StateGraph`** with seven nodes. Six of them are
deterministic. Exactly one calls a language model.

```mermaid
flowchart TD
    A[scan_folder] --> B[profile_files]
    B --> C[propose_scheme]
    C --> D[plan_moves]
    D --> E{{human_approval<br/>interrupt — graph pauses}}
    E -->|approved| F[execute_moves]
    E -->|edit| C
    E -->|rejected| G[summarize]
    F --> G
    G --> H([END])
```

Two properties are worth stating up front, because everything else follows
from them:

- **Only `propose_scheme` uses an LLM.** Scanning, profiling, move planning,
  execution and undo are all plain deterministic code. A language model
  proposes *names and groupings*; it never decides what actually happens to a
  file.
- **Nothing on disk is touched before `human_approval`.** `execute_moves` is
  the only node that mutates anything, and it sits behind the interrupt.
  `plan()` therefore always stops at the gate — see §6.

---

## 2. `scan_folder` — what files exist

Lists the target folder. Filesystem only; it does not index, read, or open
anything.

- Non-recursive by default (`state["recursive"]`, defaulting to
  `deps.config.recursive`). A folder that already has subfolders will only
  show its top-level files.
- Capped at `deps.config.max_files`.
- A missing folder is not an exception: it returns an empty list plus an
  error on the state.

Output: `discovered_files: list[str]`.

---

## 3. `profile_files` — attaching what we already know

This is the node that connects Organization to the rest of OmniFile. It does
**not** analyse file content. It looks each scanned file up in the metadata
store that indexing already populated, and builds a `FileProfile`.

```
_index_metadata(deps, folder)
    metadata_db.list_job_ids_by_path_prefix(folder)   # every indexed file under the folder
    metadata_db.get_by_job_id(job_id)                 # its stored record
    -> { normalised path : MetadataRecord }
```

Paths are matched through `_norm()` — `os.path.normcase(os.path.abspath(...))`
— so case and separator differences on Windows do not cause a miss.

For a file **found** in metadata, the profile carries:

| Field | Source |
| --- | --- |
| `summary` | `record.inferred.summary` |
| `title` | `record.inferred.title` |
| `language`, `author`, `page_count` | `record.inferred.*` |
| `size_bytes` | stored value, falling back to `stat()` |
| `job_id` | the indexing job, so a move can update `metadata.path` later |
| `indexed` | `True` |

For a file **not** found — never indexed, or indexed under a different path —
the profile is built from the filesystem alone: name, extension, size,
`indexed=False`, and **no summary**.

Output: `file_profiles`, plus a warning when any file is unindexed:

> `N file(s) are not indexed; grouped by name/type only.`

### Where the summary comes from

Summaries are not produced here. They are written during indexing and simply
read back. A file only has one if it was indexed and the summarisation step
succeeded for it. This is the single most important input to the whole
feature — §4 explains why.

---

## 4. `propose_scheme` — the one LLM step

Builds a JSON listing of the profiles, sends it with a system prompt, and
parses a proposed taxonomy back.

### What each file contributes to the prompt

`_listing_entry()` builds one entry per file, **omitting** fields that have
nothing to say rather than sending nulls:

```json
{
  "path": "D:\\...\\ITI - Recommender Systems Lecture 4.pdf",
  "summary": "…first 300 chars of the stored summary…",
  "title": "…",
  "filename": "ITI - Recommender Systems Lecture 4.pdf",
  "metadata": { "author": "…", "language": "…", "page_count": 42 },
  "ext": ".pdf",
  "kind": "text"
}
```

Key order deliberately mirrors the ranking the prompt asks for. An unindexed
file still produces a usable entry — just a much thinner one, typically only
`path`, `filename`, `ext` and `kind`.

### The instruction it is given

The prompt (`_SYSTEM_PROMPT`) tells the model to organise **by meaning, not
by file type**, and ranks the evidence explicitly:

> **summary → title → filename → author → extension**

with the summary dominating whenever present and extension described as "a
last-resort fallback, never a first choice."

It also imposes:

- **Specificity.** Prefer the narrowest subfield the evidence actually names.
  *Computer Vision*, *Large Language Models*, *Recommender Systems*, *NLP*,
  *Machine Learning*, *Deep Learning* and *Reinforcement Learning* are treated
  as distinct siblings and must not be merged into one another or collapsed
  into an umbrella like *Artificial Intelligence*. An umbrella is only for
  genuinely general or introductory material.
- **Normalisation.** Different *names* for the same topic collapse to one
  canonical folder — "Recommender System" / "Recommendation Systems" →
  **Recommender Systems**; "LLM" / "LLMs" → **Large Language Models**;
  "Invoices" / "Bills" / "Receipts" → **Finance**. This merges synonyms, not
  distinct subfields.
- **No generic names.** "PDF", "Documents", "Files", "Misc", "Folder1" are
  forbidden *whenever any semantic signal exists*.
- **Confidence.** If a file has no summary or title, or they are too vague,
  the model is told **not to guess** and to group that file by type instead
  ("Images", "PDF Files"). Inventing a narrow category from weak evidence is
  explicitly disallowed.

Note what the last rule means in practice: **a type-named folder is not
necessarily a failure.** It can be the correct, instructed answer for files
that carry no usable signal. §5 covers how to tell the two apart.

### Parsing the answer

Expected shape:

```json
{"folders": [{"name": "…", "rationale": "…", "files": ["<path>", …]}]}
```

`_parse_scheme()` then:

1. Strips ``` fences if present.
2. Extracts the payload with **`_json_object()`**, which walks braces from the
   first `{` to the one that closes it, skipping braces inside string literals
   and honouring escapes. It does *not* use `rfind("}")` — the model
   intermittently appends a stray brace (`…}]}}`), and taking the last one
   swallowed it, making `json.loads` reject an otherwise perfect taxonomy.
   That single character was the cause of Organization "randomly" returning
   type-named folders.
3. Drops any path the model returned that was not in the input — the model
   cannot invent files.
4. Sanitises folder names into safe single path segments
   (`_sanitize_folder()`; invalid characters become `_`, empty becomes
   `Uncategorized`).
5. Returns `None` if nothing survived, which triggers the fallback.

---

## 5. What happens when the information isn't there

There are **four distinct degradations**, at different layers. They are easy
to confuse because several end in similarly-named folders.

| # | Trigger | Behaviour | Visible signal |
| --- | --- | --- | --- |
| 1 | `metadata_db` unavailable or the lookup throws | Profile from filesystem only — no summaries at all | logged warning; every file `indexed=False` |
| 2 | A file was never indexed | That file gets no summary/title; others keep theirs | `N file(s) are not indexed; grouped by name/type only.` |
| 3 | A file *is* indexed but its summary is weak or absent | The prompt's confidence rule applies: the model groups it by type on purpose | a type-named folder, **no** warning |
| 4 | No LLM configured, the call fails, or the output won't parse | `_fallback_scheme()` — pure group-by-extension | explicit warning, see below |

Case 4 is the only true failure, and it now says so. `propose_scheme` emits:

> `Grouped by file type because no language model is configured.`

or

> `Grouped by file type because the language model call did not return a usable grouping.`

This distinction matters. Before it existed, a rate-limited API call was
indistinguishable from the model genuinely deciding those files belonged
together — both produced a silent "PDF files" folder, and the feature looked
broken when it was merely starved.

`warnings` has no reducer in `domain/state.py`, so any node writing to it must
carry forward what earlier nodes put there; `propose_scheme` and `plan_moves`
both do.

### The deterministic fallback

`_fallback_scheme()` buckets purely mechanically:

- `source_kind == "image"` → **Images**
- otherwise → `EXT files` (e.g. **PDF files**, **PPTX files**)
- no extension → **Other**

Rationale on every folder is the fixed string `"Grouped by file type."` — a
reliable marker that this path ran.

---

## 6. `plan_moves` — turning a proposal into concrete operations

Deterministic, and where the safety properties live. For each file in each
proposed folder it computes `folder / scheme_name / filename`, then:

- **Scope confinement.** `_within()` resolves the destination and requires it
  to stay inside the target folder. Anything escaping is skipped with a
  warning. A sanitised folder name cannot traverse upward.
- **No-ops dropped.** A file already at its destination produces no move.
- **Collision safety.** `_dedupe()` resolves against both what exists on disk
  and what this plan has already claimed, so two files with the same name
  from different sources cannot silently overwrite each other.
- **Writability pre-check.** If the folder is read-only, a warning is placed
  *first*, before approval — rather than letting the user approve and then
  watch every move fail.
- Each `Move` carries the `job_id`, so execution can update the stored path.

---

## 7. `human_approval` — the gate

Calls LangGraph's `interrupt()` with the planned moves and warnings. The graph
**pauses here**, and `plan()` returns.

This is why `plan()` and `execute()` are separate methods on the port: the gate
sits between them and cannot be skipped. Anything reaching `execute_moves` was
approved by a human.

The resume value routes the run (`_route_on_decision`):

| Decision | Route |
| --- | --- |
| `approved` | `execute_moves` |
| `edit` | back to `propose_scheme` — re-proposes with the feedback, then pauses again |
| `rejected` / anything else | `summarize`; nothing moves |

The default for an unrecognised value is `rejected`, so a malformed resume
cannot cause file movement.

---

## 8. `execute_moves` and undo

Execution is best-effort per file: one failure marks that move `failed` and
the run continues, rather than aborting halfway through with no record.

**Every move is journalled in reverse before it happens.** The journal entry
is `Move(src=destination, dst=origin)`, so undo is a replay, not a
recomputation — it cannot drift from what actually occurred.

`agent.undo()` replays that journal, restores `metadata.path` for each
`job_id`, and then removes folders the run created that are now empty
(`IFileOps.remove_empty_dir`, which uses `rmdir` so a directory still holding
anything is refused). Without that last step undo returned the files but left
the new folders behind — the files were back, the layout was not.

---

## 9. Reaching it over HTTP (desktop)

| Endpoint | Effect |
| --- | --- |
| `POST /organize` | Runs `plan()`. Returns the scheme, warnings, and a `planId`. Moves nothing. |
| `POST /organize/apply` | Resumes the paused graph with `approved` and performs the moves. |
| `POST /organize/undo` | Replays the journal. |

`execute()` must resume **the same** LangGraph thread the plan paused on, and
that thread lives in a `MemorySaver` owned by the agent instance. So the agent
is held between the two calls, keyed by `planId`, in a bounded map — a rebuilt
agent would have no paused thread to approve. An unknown or evicted id returns
`404`, meaning "analyse again"; the ids do not survive an API restart.

Apply and undo are **desktop-only**: they act on a local filesystem, which
cloud tenants do not have. Cloud's `/organize` stays analysis-only.

---

## 10. Reading a result

- **Semantic folder names, no warnings** — the normal path. Summaries were
  present and the model used them.
- **Type-named folders, no warnings** — the confidence rule fired. The files
  genuinely lacked usable signal; the model was instructed not to guess. Index
  them (or check that summarisation succeeded) to get better grouping.
- **Type-named folders + a "Grouped by file type because…" warning** — the LLM
  path did not complete. Check configuration or the provider; nothing is wrong
  with the files.
- **"N file(s) are not indexed"** — those specific files were grouped on name
  and extension only.
- **A read-only warning** — fix permissions before approving; every move would
  otherwise fail.
