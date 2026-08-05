# The Agent System

**A briefing document.** Section 1 is for everyone. Sections 2–6 are the
engineering detail. Section 7 is the honest list of limits, and Section 8 is
the questions you should expect, with answers.

Every claim is anchored to the code. The deeper technical reference lives at
`docs/agentic/organization_flow.md`.

---

## 1. What it is, in plain language

The RAG system answers questions about documents. The agent system **acts on
them**.

The problem it solves is one everyone in the room recognises: a folder with two
hundred files whose names are `Lecture 4.pdf`, `final_v2_FINAL.docx`,
`Scan_0043.pdf`. Nobody can find anything, and nobody will spend an afternoon
sorting it by hand.

Windows can already sort by type or by date. That is not the problem. The
problem is sorting by **what the files are about** — which requires
understanding them.

So: the agent reads what we already know about each file, proposes a set of
topic folders, shows you the plan, and only moves anything **after you
approve**. If you don't like the result, one click puts everything back.

> The one-sentence version for the CEO: *it organises a messy folder by subject
> instead of by file type, it asks permission before touching anything, and it
> is reversible.*

### The user's experience

```mermaid
flowchart LR
    A[Click<br/>Organize Library] --> B[Proposed folders<br/>appear as a tree]
    B --> C{Look right?}
    C -->|Apply| D[Files move]
    C -->|Cancel| E[Nothing happened]
    D --> F[Undo puts<br/>everything back]
```

### Why this is not "AI sorts your files"

The distinction is the whole design, and it is what a technical audience will
probe:

**The language model never touches a file.** It produces one thing — a
proposed mapping of file to folder name. Everything after that is ordinary,
deterministic, testable code: validating the proposal, planning the moves,
confining them to the target folder, resolving name collisions, executing, and
journalling for undo.

An LLM is used for the one part that genuinely needs judgment, and for nothing
else.

---

## 2. Architecture: a state machine, not a prompt

The agent is a **LangGraph `StateGraph`** with seven nodes
(`modules/agentic/application/organization_graph.py`).

```mermaid
flowchart TD
    A[scan_folder<br/><i>which files exist</i>] --> B[profile_files<br/><i>what we know about them</i>]
    B --> C[propose_scheme<br/><b>the only LLM node</b>]
    C --> D[plan_moves<br/><i>concrete, validated operations</i>]
    D --> E{{human_approval<br/><b>graph pauses here</b>}}
    E -->|approved| F[execute_moves<br/><i>the only node that writes</i>]
    E -->|edit| C
    E -->|rejected| G[summarize]
    F --> G
    G --> H([END])

    style C fill:#4a3a6a,color:#fff
    style E fill:#6a4a2a,color:#fff
    style F fill:#6a2a2a,color:#fff
```

Two invariants define the system:

| Invariant | Consequence |
| --- | --- |
| **Exactly one node calls an LLM** | Everything else is deterministic and unit-testable. A model failure degrades the result; it cannot corrupt it. |
| **Exactly one node writes to disk, and it sits after the pause** | Nothing can move without human approval. This is structural, not a policy someone remembered to apply. |

### Why a state machine rather than an autonomous loop

The fashionable design is an agent with tools that decides for itself what to
do next. We deliberately did not build that, and the reason is worth saying
out loud:

**This agent moves people's files.** An autonomous loop is non-deterministic —
the same input can produce different actions on different runs, and reasoning
about what it *could* do requires reasoning about every path it might take. A
fixed graph with one decision point has exactly one place where judgment
enters and one place where the user consents. You can read it and know what it
will do.

Autonomy is the right choice when mistakes are cheap. Here they are not.

---

## 3. Where the intelligence comes from

This is the part most worth being precise about, because it connects the agent
directly to the RAG system.

**The agent does not read your files.** It reads what indexing already learned
about them.

```mermaid
flowchart LR
    subgraph "RAG indexing — already happened"
        D[Document] --> S["summary, title,<br/>language, author, pages"]
        S --> DB[(metadata)]
    end
    subgraph "Agent — reads it back"
        DB --> P[profile_files]
        P --> L[propose_scheme<br/>LLM]
    end
```

`profile_files` looks each scanned file up in the metadata store by normalised
path and builds a profile from the **stored summary** written during indexing.
No file is re-opened, re-read or re-analysed.

That is the leverage: because the RAG side already understood every document,
organising them costs one language-model call for the whole folder — not one
per file.

### What the model actually receives

One JSON entry per file, with empty fields **omitted** rather than sent as
nulls:

```json
{
  "path": "D:\\...\\ITI - Recommender Systems Lecture 4.pdf",
  "summary": "…first 300 characters of the stored summary…",
  "title": "…",
  "filename": "ITI - Recommender Systems Lecture 4.pdf",
  "metadata": { "author": "…", "language": "…", "page_count": 42 },
  "ext": ".pdf",
  "kind": "text"
}
```

And it is told, explicitly, how to weigh those signals:

> **summary → title → filename → author → extension**

with the summary dominating whenever present, and extension described as *"a
last-resort fallback, never a first choice."*

The prompt also enforces three rules learned from real output:

- **Specificity.** *Computer Vision*, *Large Language Models* and *Recommender
  Systems* are distinct siblings and must not be collapsed into one
  *Artificial Intelligence* folder. Umbrella folders are only for genuinely
  general material.
- **Normalisation.** Different names for the same topic merge into one —
  "Recommender System" / "Recommendation Systems" → **Recommender Systems**;
  "Invoices" / "Bills" / "Receipts" → **Finance**. Synonyms merge; subfields
  do not.
- **Confidence.** If a file has no usable summary or title, the model is told
  **not to guess** and to fall back to grouping by type. Inventing a narrow
  category from weak evidence is explicitly forbidden.

### Real output

Given two files whose names share nothing:

```
Computer Vision 2.pptx                     -> Computer Vision
ITI - Recommender Systems Lecture 4.pdf    -> Recommender Systems
```

Sorting by type would have produced *PPTX files* and *PDF files*. That is the
difference the system exists to make.

---

## 4. Degrading honestly

A demo works. A product has to behave sensibly when the information isn't
there. There are **four** distinct degradations, and they are easy to confuse
because several end in similar-looking folders.

| # | Situation | Behaviour | What the user sees |
| --- | --- | --- | --- |
| 1 | Metadata store unavailable | Profiles built from filesystem only | logged warning |
| 2 | A file was never indexed | That file has no summary; others keep theirs | *"N file(s) are not indexed; grouped by name/type only."* |
| 3 | Indexed, but the summary is too weak | The confidence rule fires — grouped by type **on purpose** | a type-named folder, no warning |
| 4 | No LLM configured, call failed, or output unparseable | Deterministic group-by-extension fallback | *"Grouped by file type because …"* |

**Case 3 is not a failure.** It is the instructed answer for files carrying no
signal. Case 4 is the only true failure — and it now says so.

That distinction came out of a real bug, and it makes a good story: the feature
intermittently returned "PDF files" and looked broken. Two separate causes were
hiding behind one symptom.

1. **A stray closing brace.** The model occasionally appended one extra `}`
   after otherwise perfect JSON. The parser bounded the payload with
   `rfind("}")` — the *last* brace — which swallowed the stray one, so
   `json.loads` rejected a completely correct taxonomy and the whole thing was
   discarded. The fix walks braces from the first `{` to the one that closes
   it. **A correct answer was being thrown away over one character.**
2. **The fallback was silent.** With no warning, a rate-limited API call looked
   exactly like the model deciding those files belonged together. Now the
   fallback names its own cause.

The lesson worth stating: the visible symptom was "the AI is unreliable." The
actual cause was one character of parsing and a missing warning. Neither had
anything to do with the model's judgment.

---

## 5. Safety: what stops it doing damage

`plan_moves` converts the proposal into concrete operations, and this is where
the guarantees live:

| Guarantee | Mechanism |
| --- | --- |
| **Nothing escapes the folder** | Destinations are resolved and required to stay inside the target folder; anything else is skipped with a warning |
| **Nothing is overwritten** | Collisions resolve against both what is on disk and what this plan already claims |
| **Folder names are safe** | Sanitised to a single path segment; `<>:"/\|?*` become `_`, empty becomes `Uncategorized` — a model-supplied name cannot traverse upward |
| **Read-only folders are caught first** | Writability is checked *before* approval, so you aren't asked to approve moves that would all fail |
| **Nothing is ever deleted** | The file-operations port offers move only. Its single deletion is `remove_empty_dir`, which uses `rmdir` and therefore refuses any directory still holding something |

### Undo is a replay, not a recomputation

Before each move happens, the **reverse** move is written to a journal.

```mermaid
flowchart LR
    A["execute: root/file.pdf -> root/Finance/file.pdf"] --> B["journal: root/Finance/file.pdf -> root/file.pdf"]
    B --> C[undo replays the journal]
```

Undo does not recalculate where files should go — it replays what actually
happened, in reverse. It cannot drift from reality, and a partially-completed
run undoes exactly the part that completed.

Undo also removes the folders the run created once they are empty, because
otherwise "undo" returns the files but leaves the new layout behind. The files
would be back; the folder would not be.

---

## 6. The approval gate

`human_approval` calls LangGraph's `interrupt()`. The graph genuinely
**pauses** — its state is checkpointed and the call returns.

This is why the public interface has `plan()` and `execute()` as separate
methods (`contracts/organization_agent.py`): the gate sits between them and
cannot be bypassed. Anything reaching `execute_moves` was approved by a person.

Resuming routes the run:

| Decision | Route |
| --- | --- |
| `approved` | execute the moves |
| `edit` | back to `propose_scheme` with feedback — re-proposes, pauses again |
| `rejected` *or anything unrecognised* | nothing moves |

The default for an unrecognised value is **reject**, so a malformed resume can
never cause file movement. Fail-safe, not fail-open.

Over HTTP this becomes three endpoints:

| Endpoint | Effect |
| --- | --- |
| `POST /organize` | Plan only. Returns the proposal and a `planId`. Moves nothing. |
| `POST /organize/apply` | Resumes the paused graph with approval; performs the moves. |
| `POST /organize/undo` | Replays the journal. |

`execute()` must resume the *same* paused graph, so the agent is held between
the two calls, keyed by `planId`, in a bounded map. An unknown id returns 404 —
"analyse again" — rather than silently doing something else.

---

## 7. Honest limits

| Limit | Detail |
| --- | --- |
| Quality depends on summaries | Unindexed files can only be grouped by name and extension |
| Non-recursive by default | Only top-level files of the target folder are considered |
| Capped at 200 files per run | `AgentConfig.max_files`; a deliberate bound, not a technical ceiling |
| Plans do not survive an API restart | The paused graph lives in memory; a stale `planId` returns 404 |
| One folder at a time | No cross-folder or whole-drive reorganisation |
| Taxonomy is not stable across runs | Two runs on the same folder can name a folder slightly differently; normalisation rules reduce this but do not eliminate it |

---

## 8. Questions you should expect

**"What if the AI puts a file in the wrong place?"**
You see the full plan before anything moves, and you can cancel. If you applied
it already, Undo replays the journal and puts every file back. And the model
only ever proposes *names* — it never chooses a destination path; that is
computed and validated by ordinary code.

**"Could it delete or overwrite something?"**
No. The file-operations interface exposes move, not delete. Collisions are
resolved to a new name rather than overwritten. Its one deletion removes an
empty folder, and refuses if anything is inside.

**"Could it move files outside the folder?"**
Every destination is resolved and required to stay inside the target folder;
anything else is skipped and reported. Folder names from the model are
sanitised into a single path segment, so `../..` cannot be smuggled through.

**"Why not let the agent decide autonomously?"**
Because it moves people's files. An autonomous loop is non-deterministic, and
verifying it means reasoning about every path it might take. A fixed graph with
one decision point and one consent point is something you can read and be sure
of. We chose auditability over autonomy deliberately.

**"How is this different from sorting by file type?"**
Sorting by type gives *PDF files* and *PPTX files*. This gives *Computer
Vision* and *Recommender Systems* — from two files whose names share nothing.
Notably, group-by-type is exactly what the system falls back to when it has no
signal, which tells you how much the signal is worth.

**"What does it cost per run?"**
One language-model call per folder, not per file — because the expensive
understanding already happened during indexing. Organising a folder is
essentially free.

**"Does it work if the files aren't indexed?"**
It runs, but on names and extensions only, and it says so in a warning. The
quality difference is the entire value of the feature.

**"What if the language model is down?"**
It falls back to deterministic grouping by extension and tells you that is what
happened. The pipeline never breaks — it degrades, visibly.

**"How do you test something with an LLM in it?"**
Six of the seven nodes have no LLM and are tested directly. The file operations
sit behind an interface with an in-memory implementation, so move, collision,
scope-confinement and journal logic are all verified without touching a disk.
The LLM node is tested by feeding it recorded outputs — including the
malformed one from the real bug in §4.

**"What would you build next?"**
Persist paused plans so a `planId` survives a restart; make recursive
organisation a first-class option with per-subfolder review; and let a user
correct one file's placement and have the agent learn that preference for the
next run.
