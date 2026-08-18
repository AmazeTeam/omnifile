# Unbounded Consumption

Desktop. Status: implemented, tested, verified over real HTTP. In PR #17 (open, mergeable).

## 1. The real problem

Three things in OmniFile cost money or capacity per use: the tokens in one
request, the number of model calls running at once, and the vision-model calls
an indexing run schedules. All three were unbounded, and all three are trivial
to trigger without meaning to — a pasted document into Ask, a stuck retry loop
in the UI, or a folder of image-heavy PDFs.

The existing VLM retry/backoff already handles one failing call well. It does
nothing about *how many* calls get scheduled.

## 2. What was found

**No input bounds at all.** `AskRequest` was `question: str` and
`topK: int = 5` — any length, any integer. The question matters more than it
looks: it is interpolated into the prompt verbatim and, unlike retrieved
passages, never passes through the context budget, so a 10 MB paste becomes a
10 MB prompt. `SettingsIn` was equally open: `maxTokens=1_000_000` was accepted
and would make every subsequent answer as expensive as a thousand normal ones.

Retrieval *does* already clamp `top_k` (`min(query.top_k, max_top_k)` in
`search_services.py`), so that one was partially covered — but an absurd value
was silently accepted rather than refused.

**No concurrency control anywhere.** Searching `apps/` for `Semaphore` or `429`
returned nothing. Any number of `/ask` requests could run simultaneously, each
holding an open model call.

**Unbounded VLM work per run.** `ExtractionWorker._enqueue_images` looped over
every extracted image with no cap, one VLM call each. One PDF can carry
thousands of images and a folder multiplies that by its file count, so a single
"index this folder" could schedule effectively unlimited paid inference.

## 3. What was fixed

**Limits in one place** — [`config/api.py`](../../omnifile/config/api.py), plain
module constants rather than a dataclass because
[`api_shared/wire.py`](../../omnifile/apps/api_shared/wire.py) needs them at
class-definition time for pydantic `Field` constraints. That is what makes an
oversized request fail validation *before* the route body runs: no retrieval,
no prompt, no tokens.

| Limit | Value |
|---|---|
| `MAX_QUESTION_CHARS` | 4 000 (~1 000 tokens) |
| `MAX_TOP_K` | 50 |
| `MAX_OUTPUT_TOKENS` | 8 192 |
| `MIN/MAX_CONTEXT_TOKENS` | 256 / 32 000 |
| `MAX_CONCURRENT_ASK` | 2 |
| `MAX_CONCURRENT_ORGANIZE` | 1 |
| `MAX_VLM_CALLS_PER_RUN` | 500 |

Applied to `AskRequest` and `SettingsIn`, which are **shared with cloud**, so
both backends get the bounds.

**Concurrency guard** — new
[`apps/api_shared/concurrency.py`](../../omnifile/apps/api_shared/concurrency.py).
An in-memory `ConcurrencyLimiter` (non-blocking `BoundedSemaphore`) returning
429 with `Retry-After` rather than queueing: a caller waiting behind a full
queue has still committed the work, and the desktop UI can say "busy" instead
of appearing to hang. `BoundedSemaphore` specifically, so a mismatched
acquire/release raises instead of leaking a slot and slowly throttling the app
to zero.

Two limiters: `ASK_LIMITER` (2) covers `/ask` **and**
`/settings/test-connection`, since that endpoint makes a real model call and a
"test" that bypassed the cap would be the obvious way around it.
`ORGANIZE_LIMITER` (1) is separate, so a slow analysis cannot consume Ask's
capacity.

**Streaming holds its slot for the whole generation.** `/ask` acquires before
the `StreamingResponse` is built and releases inside
`hold_until_stream_ends`'s `finally`. Releasing at construction would cap
nothing — the response object is created in microseconds while the generation
it represents runs for seconds. The `finally` covers all three endings:
completion, mid-stream error, and client disconnect (a cancelled generator),
the last of which matters because desktop users stop answers routinely and a
slot leaked there would be permanent.

**Per-run VLM budget** — new
[`modules/text_indexing/domain/run_budget.py`](../../omnifile/modules/text_indexing/domain/run_budget.py).
`RunBudget` is a thread-safe counter (extraction runs on several worker
threads; without the lock two could read the same count and both admit the call
that crosses the limit). `_enqueue_images` claims the whole document's image
count up front and stops at the granted allowance. Grants are **partial** — a
document straddling the limit still gets some images analysed rather than none,
and the shortfall is logged. The factory creates one budget shared by every
extraction worker and the engine; `engine.start()` resets it, which is what
makes the ceiling per *run* rather than per process (without the reset, a
long-lived backend would exhaust it once and never caption another image).

`/index/status` now reports `vlmCallsUsed` / `vlmCallsLimit`, so a truncated
run is distinguishable from documents that simply had no images.

## 4. Key files

| File | Change |
|---|---|
| `omnifile/config/api.py` | all limits (was an empty stub) |
| `omnifile/apps/api_shared/wire.py` | `Field` bounds on `AskRequest`, `SettingsIn` — shared with cloud |
| `omnifile/apps/api_shared/concurrency.py` | new — `ConcurrencyLimiter`, `hold_until_stream_ends` |
| `omnifile/apps/api/routes/ask.py` | acquire before the response, release when the stream ends |
| `omnifile/apps/api/routes/settings.py` | `test-connection` shares Ask's limiter |
| `omnifile/apps/api/routes/organize.py` | analysis under `ORGANIZE_LIMITER` |
| `omnifile/apps/api/routes/indexing.py` | status reports the VLM budget |
| `omnifile/modules/text_indexing/domain/run_budget.py` | new — thread-safe per-run counter |
| `omnifile/modules/text_indexing/application/stage_workers.py` | `_enqueue_images` claims from the budget |
| `omnifile/modules/text_indexing/application/{factory,engine}.py` | one shared budget; reset per run; reported in `status()` |

## 5. Tests and verification

[`tests/unit/test_unbounded_consumption.py`](../../tests/unit/test_unbounded_consumption.py)
— 27 tests. Beyond the obvious bounds, the ones worth naming:

- **Streaming slot held mid-generation** — a second acquire is attempted *from
  inside* the running generator and must be refused on every chunk. A limiter
  released at construction passes a naive test and fails this one.
- Slot released on stream error and on `aclose()` (what Starlette does on
  disconnect).
- Slot released when a handler raises; over-release is loud.
- `RunBudget` thread safety: 8 threads × 50 claims against a 100 limit grants
  exactly 100.
- Partial grants, and per-run reset.
- A realistic long question still passes, so the bound does not break normal use.

**Live verification over real HTTP** (backend on a scratch port):

```
10k-char question      -> 422        maxTokens=1_000_000   -> 422
topK=99999             -> 422        contextTokens=1e9     -> 422
empty question         -> 422        temperature=99        -> 422

8 simultaneous /ask    -> {200: 2, 429: 6}
4 simultaneous /organize -> {200: 1, 429: 3}
/index/status          -> vlmCallsLimit: 500, vlmCallsUsed: 0
```

Each Ask client drained the **entire** SSE stream before exiting, so the
concurrency result also demonstrates the slot outliving the response object —
had it released early, more than two would have been admitted.

**Regression:** 352 unit tests pass; the 2 `test_retrieval` failures are
pre-existing and documented in `CLAUDE.md`.

## 6. Remaining trade-offs

- **Concurrency limits are per process and in memory.** Correct for desktop
  (one user, one machine) and deliberately not distributed — no Redis, no
  shared store. Cloud inherits the input bounds via the shared wire models but
  **not** these limiters, which would need a per-tenant design that was
  explicitly out of scope.
- **This caps simultaneous work, not usage over time.** A user can issue two
  requests, wait, and issue two more indefinitely. There is no token ledger,
  daily cap, or billing integration by design.
- **`MAX_QUESTION_CHARS = 4 000` will reject a genuinely long question.** The
  cost of a wrong ceiling here is a clear 422, not silent truncation — but it
  is a real product constraint and the number is a judgement call.
- **The VLM budget is per run, so re-running indexing grants another 500.**
  That is intended (a new run is a new user decision) and means the ceiling is
  not a lifetime cap on a repeatedly-indexed corpus.
- **A truncated run leaves some images uncaptioned**, and the affected
  documents look identical to ones without images apart from the status counter
  and a log line. Surfacing it per document in Library would be the next step;
  it was not done here.
- **The 429 has no queueing or automatic retry.** The client is told to try
  again; the UI does not yet do so on the user's behalf.
