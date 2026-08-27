# Changelog

Running record of functional and architectural changes on this branch, kept
in sync with the code. Newest first. Each entry gives the symptom/ask, root
cause where one was found, the fix, and how it was verified — see the linked
commit for the full diff and reasoning.

---

## Ask "Index file/folder": a successful index could permanently fail to show as indexed

**Symptom:** attach an unindexed file/folder to Ask, click "Index file"/"Index folder", indexing
genuinely completes (confirmed independently via Library/Search) — but the attachment chip never
updates to ready. Removing the attachment and re-selecting the exact same path was the only thing
that fixed it.

**Investigation:** reproduced live against a real backend by driving `indexAttachment` directly and
polling its state every ~700ms. With the chip's path held byte-identical from attach through
index through re-check, the flow worked correctly — poll loop exits once `GET /index/status`
reports the run drained, `POST /ask/scope/resolve` comes back with the real `jobIds`/`docCount`,
chip flips to ready. The failure only appeared once the query path differed from what
`File_Discoverer.discover_path` actually stored: it calls `Path(path).resolve()` before yielding
anything, so `metadata.path`/`path_normalized` is always the CANONICAL form (true on-disk case,
`.`/`..` collapsed, symlinks/junctions/reparse points followed) — but `resolve_scope`
(`apps/api/routes/ask.py`) compared the raw, unresolved client-supplied path against it, for both
the exact-file lookup and the folder-prefix lookup. Any path a real Windows environment can hand
back that `.resolve()` would change — a case difference, a mapped drive, a OneDrive-style reparse
point (this very repo lives under `OneDrive\Desktop`) — indexes successfully and then compares two
permanently different strings forever after. Not a race: no amount of polling fixes a string
mismatch. "Remove and reselect" only ever appeared to fix it because a different path-supplying
route (e.g. a native picker dialog) happened to hand back an already-canonical path for the same
file, not because anything about resolution itself changed.

**Fix:** `resolve_scope` now calls `Path(raw_path).resolve()` once per path and matches against
that for both lookups, mirroring discovery exactly. The wire response still keys `path` by what
the client sent (`attachments-store.ts`'s `byPath` lookup depends on that), only the *matching* is
resolved. Also closed a related gap surfaced while fixing this: a run that finished with the
attachment still unindexed was indistinguishable from "never attempted" — same "resolved, docCount
0" state, same bare Index-again button, no hint a real attempt just failed. `indexAttachment` now
checks `GET /index/status`'s `failedFiles` (attributed by path prefix — `begin-indexing.ts`'s new
shared `failuresUnder`, factored out of `use-library.ts`'s own identical attribution, since the
backend has no per-run concept of "these failures belong to this request") and surfaces a genuine
failure as the chip's `error` state with the real reason, instead of silently re-offering the same
button. A folder where only *some* files failed is unaffected — it keeps its real partial
`docCount`, matching Library's own partial-success model, since only-just-failed vs.
never-attempted was the actual gap, not partial vs. full success.

**Verification:** `test_ask_scope_route.py` gained two tests using a `..` traversal specifically
(not case) to prove this is genuinely about resolution — both fail on the pre-fix code and pass
after. `attachments-store.test.ts` gained three tests: a genuine failure surfaces as `error` with
the real message, a folder with partial failures stays `resolved` with its real count, and an
unrelated failure elsewhere in the global `failedFiles` list is never misattributed to this
attachment. 101 frontend tests pass (up from 98), 70 targeted backend tests pass. Live-verified
end-to-end against a real backend: an attachment added through a deliberately unresolved (`..`)
path now correctly flips to `resolved` with a real `jobId` once indexing finishes, no manual
reselect needed.

---

## Search Configuration settings: search mode (dense/sparse/hybrid) and reranking, both persisted and wired to Search and Ask

**Ask:** expose retrieval strategy and reranking as real Settings, applying to the actual
retrieval pipeline (not just the UI), reusing `DenseRetriever`/`BM25Retriever`/
`HybridSearchService`/the existing cross-encoder reranker rather than building anything new.

**Architecture:** two new `RetrievalConfig` fields (`search_mode: SearchStrategy`,
`use_reranker: bool` already existed) threaded through the one composition root every retrieval
caller already shares:

- `search_mode` is a **live in-place mutation**, the same pattern `default_top_k` already used.
  `HybridSearchService` and the new `RagAnswerer.retrieve()` (Ask's RAG pipeline, post-agent-merge)
  are both handed the *same* `RetrievalConfig` instance by reference at startup
  (`apps/api/main.py`), so `POST /settings` writing `retrieval.search_mode = ...` reaches the very
  next `GET /search` or Ask turn with zero rebuild. `GET /search`'s own `strategy` query param
  (previously hardcoded to default `HYBRID`) now falls back to this setting instead — the frontend
  never sends `strategy` today, so this setting is what actually decides Search's behavior.
- `use_reranker` is fixed at `HybridSearchService` construction time, not read per call — toggling
  it rebuilds `search_service` via the existing `build_search_service` factory (reusing the
  already-built embedder/vector_store/metadata_db, so only the BM25 index and, if turning it on,
  the cross-encoder model reload), then rebuilds `answer_service`/`chat_agent` exactly like an
  LLM/VLM settings change already does.

Both persist to `app_settings` (new `search_mode`/`reranking_enabled` columns, via the same
`ALTER TABLE ADD COLUMN IF NOT EXISTS` migration `embedding_dimension` needed — `CREATE TABLE IF
NOT EXISTS` alone doesn't add a column to an existing install). Current behavior is the default:
`search_mode` defaults to `HYBRID`, `use_reranker` keeps its existing desktop-startup default
(`True` unless `OMNIFILE_DISABLE_RERANKER=1`) when nothing is persisted yet. Desktop-only for now
— `apps/api_cloud`'s settings route shares the wire shape but doesn't yet apply either field to a
tenant's `RetrievalConfig`.

**Bug found and fixed in the same pass, not introduced by it:** `default_top_k` was already being
written to `app_settings` on every `POST /settings`, but `apps/api/main.py` built a fresh
`RetrievalConfig()` at startup from hardcoded dataclass defaults plus only an env-var override for
`use_reranker` — `persisted.default_top_k` was never read back in, so a saved "Default results"
value silently reverted to `10` on every backend restart. Found while wiring the new settings'
persistence (which needed the same read-back main.py wasn't doing); fixed for all three fields
together rather than leaving `default_top_k` broken while its two new neighbors worked.

**Out of scope, flagged separately (not fixed here):** the recent `agent`-branch merge (PR #24)
rewrote `/ask`'s retrieval into a new `rag_answerer.py` and, in doing so, reintroduced a
truthy-check bug (`if scope_job_ids` instead of `if scope_job_ids is not None`) that an earlier,
not-yet-merged branch had already fixed — an empty-list scope (every attached file/folder turned
out unindexed) now gets the wrong refusal wording again. Also: `pytest` run from the repo root
currently fails to even collect (two test files added by the same merge import
`tests.unit.test_retrieval` as a dotted package that doesn't exist — no `tests/__init__.py`
anywhere), and three image-pipeline integration tests fail on a clean database independent of any
change here. All three are pre-existing, confirmed by reproducing them against unmodified `main`.

**Verification:** new/updated unit tests — `test_search_route.py` (strategy falls back to the
Settings default when the query param is omitted, and an explicit param still overrides it),
`test_search_tool.py` (a `RetrievalConfig.search_mode` reaches `SearchTool`'s query; a
`RagAnswerer` built without one keeps `Query`'s own `HYBRID` default), `test_settings_persistence.py`
(round-trips `search_mode`/`reranking_enabled` through Postgres). 107 targeted unit tests pass; two
known-flaky `test_retrieval.py` tests (documented above in this file) reproduce identically on a
dirty database and pass clean, unrelated to this change. `pnpm build`/`lint`/`test`: clean, 56
tests. Live-verified against a real backend + real Postgres on an isolated port (to avoid
disturbing an already-running dev session): `POST /settings {"searchMode":"sparse"}` persisted to
`app_settings`, survived a full process restart, and `rerankingEnabled` toggling off then back on
both rebuilt `search_service` successfully with `GET /search` still returning 200 throughout.

---

## Agent-branch merge reintroduced the stale-scope refusal bug, plus a Query.job_ids=[] crash

**Symptom:** attaching only unindexed files/folders to Ask and asking a question either crashed
retrieval (`ValueError: job_ids must be None or a non-empty list.`) or, once that was worked around,
gave the generic "nothing is indexed at all" refusal instead of naming the attachment as the cause.

**Root cause:** both fixes for this exact scenario had already landed once, on the not-yet-merged
`fix/scoped-file-folder-ask` branch (see "Scoped Ask: a real leak..." below) -- but the `agent`
branch's "RAG Search as a tool" refactor (PR #24) rewrote the same retrieval logic into a new
`rag_answerer.py` and moved `Query`'s validation, without carrying either fix forward:
`RagAnswerer.retrieve()` went back to a truthy check (`if scope_job_ids`) instead of
`is not None`, and `Query.__post_init__` (`modules/shared/schemas.py`) went back to rejecting
`job_ids=[]` outright.

**Fix:** removed the `job_ids=[]` rejection in `Query.__post_init__` (an empty list is a real,
deliberate scope -- "every attached file/folder turned out unindexed" -- not an invalid one).
Restored the `is not None` check and the `count == 0` branch of `_scope_refusal_text` in
`rag_answerer.py`, so an empty scope gets "None of the attached files or folders are indexed yet,
so there's nothing to answer from." instead of crashing or the generic no-context message.
Confirmed `answer_service.py` no longer has its own copy of this logic post-merge (it fully
delegates to `RagAnswerer`), so this is the one fix point -- covers `/ask`, the chat agent's
`SearchTool`, and cloud alike.

**Verification:** ported `test_scope_job_ids_empty_list_is_a_real_scope_not_unscoped` into
`test_generation.py` as an explicit regression guard against the merge dropping the fix again.
116 targeted tests pass (generation, search tool, chat agent, retrieval, search route, search
filters); backend isolation check clean.

---

## Files/folders indexed from Ask now show up as real Library sources

**Ask:** clicking "Index" on an unindexed Ask attachment genuinely indexed the content (Search and
scoped Ask both found it afterward), but Library never knew about it -- the file was searchable
with no way to see it, remove it, or re-sync it from the screen that's supposed to be the one place
for exactly that.

**Investigation:** `useLibraryStore`'s "Source" is an explicit, documented frontend-only v1 concept
(`library-store.ts`) -- the backend has no folder/source concept at all, only a flat permanent
`metadata` table. Ask's `indexAttachment` called `POST /index` directly, bypassing
`useLibraryStore` entirely, so nothing ever added an entry there. Library itself is a flat list (no
folder hierarchy), and `LibrarySourceRow`/`RemoveFolderDialog` turned out to already be generic
enough (path/displayName/health/documentCount, no folder-only assumptions in the row itself) to
represent a single FILE, not just a folder -- Library's own "Add Folder" flow just never happened
to exercise that shape before.

**Design:** rather than choosing between "nest under its root folder" and "show at the top level,"
do both, driven by what's actually already tracked: `features/library/lib/begin-indexing.ts` (new)
adds `findCoveringSource(path)`, which checks whether an *already-tracked* Library folder already
covers the path (exact match, or an ancestor). If yes, the existing folder already represents it --
its own document count includes the new file automatically via the backend's existing path-prefix
counting, so nothing new is created. If no covering source exists (the common case -- an ask-picked
file whose folder was never added to Library), a standalone top-level Library source is created for
it. Either way, it's discoverable.

The actual start-indexing logic moved out of `use-library.ts`'s `beginIndexing` into a new shared
`beginIndexingSource(path, {existingId, isFolder})` in the same module -- the ONE place both
Library's own "Add Folder" -> "Start indexing" and Ask's "Index this file/folder" start a run and
register/update the Library source, so a source behaves identically regardless of where it was
added: same `LibrarySource` shape, same store, same real `POST /index`/`GET /index/status` calls,
same remove/re-sync/status UI. `LibrarySource` gains `isFolder?: boolean` (Library's own flow always
sets it `true`; Ask passes the real value) so remove/status copy reads correctly for a file
("Remove file" vs "Remove folder").

**Fixed during implementation (three real bugs, found while building/testing this):**
- `beginIndexingSource` originally swallowed `startIndexing`'s error internally (to update the
  Library source gracefully) without re-throwing, so Ask's `indexAttachment` had no way to know a
  run never actually started and would proceed into its own polling loop for nothing, crashing with
  a `.active` read on `undefined`. Now re-throws after updating the Library-side state either way;
  `use-library.ts`'s thin wrapper swallows it again for its own callers, which never awaited a
  result.
- The "another run already active -> queue, don't fail" check compared the error message against
  the substring `"already running"` -- the backend's real 409 detail is `"An indexing run is
  already active."` (`apps/api/routes/indexing.py`), which never contains that substring. This
  queueing path has silently never fired since it was written; every busy-conflict fell through to
  "failed" instead. Fixed to check for `"already active"`.
- `GET /index/document-counts` matches by path *prefix*, with a trailing separator appended
  (`normalize_folder_prefix`) -- exactly right for a folder, but it can never match a single file's
  own exact path (the query ends up longer than the stored value), so a freshly-indexed file source
  showed "0 documents" despite indexing having genuinely succeeded -- caught live while manually
  verifying this feature. New shared `resolveDocumentCount(source)` (same module) branches: a file
  uses the exact-match `/ask/scope/resolve` lookup instead (reusing data already fetched where
  possible, e.g. in `indexAttachment`'s completion step); a folder keeps using
  `getDocumentCounts`. Both `use-library.ts`'s own poll-loop completion and its `refreshDocumentCounts`
  (the on-mount/periodic batch refresh, previously unconditional over every source) now split
  folders from files. Also fixed in passing: `LibrarySourceRow`'s document count always said "1
  documents" (no singular form).

**Verification:** new tests -- `begin-indexing.test.ts` (`findCoveringSource`'s exact/ancestor/
no-match/case-insensitivity cases including a same-prefix-but-different-folder guard;
`beginIndexingSource`'s registration, id reuse, the queue-and-rethrow and fail-and-rethrow paths;
`resolveDocumentCount`'s file vs. folder branch and its fallback-on-error behavior) and new/updated
cases in `attachments-store.test.ts` (`indexAttachment` creates a real Library source with the
right count, reuses an existing exact-match source rather than duplicating it, skips creating a
duplicate when an ancestor folder already covers the path, and uses the folder-counting path only
for folder attachments). Manually verified live end-to-end against a real backend: attached and
indexed a standalone file from Ask, confirmed it appeared in Library with the correct "1 document"
count (reproduced the "0 documents" bug first, then confirmed the fix), clicked "Sync now" from
Library successfully, then "Remove file" -- confirmed both the Library UI and the permanent
`metadata` table reflected the real removal, exactly as they would for a folder added through
Library itself. Full backend-unaffected; frontend `build`/`lint`/`test` clean (88 tests, up from 84).

---

## Scoped Ask: a "ready" attachment chip could hold a stale job_id and silently refuse

**Symptom, reported with a screenshot:** attached `OmniFile_SRS.pdf` via the "Index this file"
flow, chip showed as normal/ready (no "not indexed" badge), asked a question the file clearly
answers ("what is omnifile") -- got "The 1 attached file doesn't contain enough information to
answer this question." every time.

**Root cause:** querying the backend directly with the file's *current* job_id, scoped, answered
perfectly (see `docs/retrieval.md`) -- so retrieval itself was never broken. The chip's cached
`jobIds` (written once, at attach time or when `indexAttachment` finishes) had gone stale: nothing
ever re-validated it against the index later. If the underlying file gets re-indexed, removed, or
the index otherwise changes after a chip resolves, the chip keeps showing "ready" with a job_id
that no longer matches any real chunk -- `Query.job_ids=["<stale-id>"]` then correctly resolves to
zero results and correctly refuses (exactly the "no fallback to the unscoped index" guarantee
working as designed), but the *scope itself* was wrong, and nothing told the user why.

**Fix:** `attachments-store.ts` gains `refreshScopes()` -- re-resolves every current attachment's
path against `POST /ask/scope/resolve` (the exact same call `addPaths`/`indexAttachment` already
make; no new mechanism) and writes the fresh `jobIds`/`docCount` back onto each chip. `use-ask.ts`
now calls this immediately before every `submit()` instead of reading each chip's cached `jobIds`
directly, so the scope sent to `/ask` always reflects the index's current state, not whatever was
true when the chip last resolved. Fails closed on a resolve error (`[]`, not the stale cached ids)
-- an empty scope refuses safely; falling back to a possibly-wrong cached job_id could silently
answer from content the user didn't actually attach, the same class of leak an earlier entry in
this file already hardened against. Skips a chip currently `"indexing"` -- that transition stays
owned by `indexAttachment`'s own poll loop.

**Verification:** new tests -- `attachments-store.test.ts`'s `refreshScopes` (fresh job_ids
returned and written back, stale cache overridden, a currently-indexing chip left untouched, fails
closed on a resolve error) and `use-ask.test.ts` (stale cached job_id is never sent, only the
freshly-resolved one is; the closed-fail case). Backend re-confirmed correct by direct query
(see above). Full `build`/`lint`/`test` clean (73 frontend tests, up from 68).

---

## Scoped Ask: drag-and-drop covered by the same fix, plus test coverage for the previously-untested wiring

**Ask:** re-review the "not indexed" attachment + "Index this file/folder" work below specifically
for the drag-and-drop entry point (dropping a file/folder onto the Ask tab), not just the Browse
button, and add tests -- neither `use-file-drop-zone.ts` nor `AttachmentChip.tsx` had any test
coverage before this.

**Finding:** no code change was needed. `use-file-drop-zone.ts`'s `"drop"` handler calls
`useAttachmentsStore.getState().addPaths(event.paths)` -- the exact same store action
`AskComposer.tsx`'s Browse-button handlers (`handleAddFiles`/`handleAddFolder`) call. Drag-and-drop
and Browse have always converged on one shared path (detect indexed status, mark "not indexed",
offer "Index file"/"Index folder", auto-update once indexing finishes) -- the previous entry's fix
already covers both entry points identically.

**New tests** (previously zero coverage for this wiring): `use-file-drop-zone.test.ts` (enter/leave
toggle `isDragOver` without touching attachments; a `"drop"` event calls `addPaths` with the
dropped paths; no subscription at all when `canDropFiles` is false, i.e. the web adapter; cleans up
its listener on unmount) and `AttachmentChip.test.tsx` (an indexed attachment shows no "not
indexed"/Index UI; an unindexed file offers "Index file", an unindexed folder "Index folder";
clicking it calls `onIndex`; the `"indexing…"` state shows no button; a still-`"resolving"` chip
shows neither).

**Verification:** re-ran the full live end-to-end flow through the real browser UI (not just curl)
against a fresh backend and two real files, one pre-indexed and one not -- confirmed the
already-indexed file attaches normally and contributes to the scope immediately (no "not indexed"
shown), the unindexed file is clearly marked with a working "Index file" action, clicking it fires
a real `POST /index`, the chip auto-updates to ready with no page reload or navigation away from
Ask, and a scoped question against both then answers correctly, citing only the two attached
files. Full backend + frontend `build`/`lint`/`test` clean (68 frontend tests, up from 57).

---

## Scoped Ask: a real leak (unscoped fallback) and a crash, both from unindexed attachments; plus "Index this file/folder"

**Ask:** review the existing "Ask about specific files or folders" feature end-to-end (backend
retrieval correctness and the frontend), then add: when an attached file/folder turns out not
indexed, show it clearly in the UI (not silently dropped or rejected) with an "Index this
file"/"Index this folder" action that reuses the existing indexing pipeline.

**Root cause (the leak):** `use-ask.ts` computed `scopeJobIds` by filtering attachments to
`status === "resolved" && docCount > 0` before flat-mapping `jobIds`, then collapsed an empty
result to `undefined`. If **every** attachment turned out unindexed, this made the request
indistinguishable from "nothing attached at all" — Ask silently searched the *entire* index and
answered from documents the user never attached, with the answer's own wording ("The attached
content describes...") actively misrepresenting where it came from. Confirmed live: attaching
only an unindexed folder and asking about content that exists elsewhere in the index returned a
real, cited answer from an unrelated file.

**Root cause (the crash):** the fix for the leak requires sending a real, empty `scopeJobIds: []`
when every attachment is unindexed (distinct from `undefined` = no attachment). `Query.job_ids`
rejected `[]` outright (`ValueError`, the same "must be None or non-empty" convention every other
optional list field on `Query` follows) — and that raise happened inside
`HybridSearchService.search()`, called from `answer_service.stream()` at a point in
`apps/api/routes/ask.py`'s `event_stream()` that runs **outside** its own `try/except`. The result
was an unhandled exception mid-stream: `StreamingResponse` had already sent headers, so the
client got a `200` with a silently truncated, empty body — no SSE `error` frame, no clean failure.
Confirmed live via a direct `POST /ask` with `scopeJobIds: []`.

**Also found, same code path:** `AnswerService._prepare`'s refusal-wording selection used
`if scope_job_ids else _NO_CONTEXT` — a truthy check, so even once `[]` stopped crashing, it would
silently fall through to the generic "nothing is indexed at all" refusal instead of the
scope-specific one, hiding from the user that a real scope *was* applied.

**Fix (three layers, all required together):**
- `modules/shared/schemas.py`: `Query.job_ids` now accepts `[]` — a deliberate, different-from-`None`
  state meaning "scoped to nothing real." (`Query.filters` keeps rejecting `[]`; that field's
  semantics are narrowing, not identity/scope, so an empty list there really is ambiguous.)
- `modules/generation/application/answer_service.py`: refusal-wording check changed to
  `is not None`; `_scope_refusal_text` gets a dedicated, honest message for the zero-attachment-
  content case ("None of the attached files or folders are indexed yet...") instead of a
  grammatically-odd "The 0 attached files don't contain enough information..." fallthrough of the
  non-empty-case wording.
- `apps/ui/src/features/ask/hooks/use-ask.ts`: `scopeJobIds` is now `undefined` only when
  `attachments.length === 0`; any attachment at all (regardless of whether it resolved to real
  content) sends the real, possibly-empty job_ids array.

**Also fixed, found during review (not the leak, a separate bug in the same endpoint):**
`apps/api/routes/ask.py`'s `POST /ask/scope/resolve` determined `isFolder` purely from whether
`MetadataDB.get_by_path` found a match — so a real, unindexed *file* always fell into the "not
found" branch and was misreported as `isFolder: true`. This route is desktop-only (confirmed: no
equivalent exists in `apps/api_cloud`) and always refers to a path on the same machine, so it's
safe to check the real filesystem when the database lookup misses; now does
(`Path(raw_path).is_file()`) before falling back to the folder-prefix search. Matters because the
new "Index this file/folder" action's copy and `POST /index` semantics differ by this exact flag.

**New feature — "Index this file/folder":** `attachments-store.ts`'s `indexAttachment(id)` reuses
the existing pipeline exactly, no new indexing mechanism: `POST /index` (already indexes a single
file path correctly — `File_Discoverer.discover_path` branches on `os.path.isfile`, confirmed it
does not walk the parent directory) via the same `real-library.ts::startIndexing` Library's own
"Start indexing" button calls, polls `GET /index/status` the same way `use-library.ts` does, then
re-resolves the one path via the existing `/ask/scope/resolve` once the run goes idle. Offered on
any attachment chip with `status === "resolved" && docCount === 0` (`AttachmentChip.tsx`), labeled
"Index file"/"Index folder" by the (now-correct) `isFolder` flag, with a tooltip making the folder
case's recursive scope explicit ("Indexes every supported file inside this folder, including
subfolders.").

**Verification:** new tests — `tests/unit/test_generation.py` (empty-list scope refusal wording
and no-crash), `tests/unit/test_retrieval.py` (`Query(job_ids=[])` construction and
`HybridSearchService.search()` resolving it to `[]`), `tests/unit/test_ask_scope_route.py` (new —
`isFolder` correctness for indexed files, unindexed files, unindexed folders, a since-deleted
path, and a mixed request), `apps/ui/.../attachments-store.test.ts` (new — `indexAttachment`'s
start/poll/re-resolve flow, no-op on an already-indexed attachment, error surfacing, and stopping
cleanly if the chip is removed mid-poll) and `.../use-ask.test.ts` (new — the exact `scopeJobIds`
regression: zero attachments → `undefined`, all-unindexed → real `[]`, mixed → only the real
job_ids). All existing scoping tests re-verified passing (no prior test exercised
`scope_job_ids=[]`, which is why this shipped unnoticed). Full backend suite and frontend
`build`/`lint`/`test` clean. Manually verified live end-to-end against a real backend and the real
demo corpus: single-file scope, multi-file scope, folder scope, cross-file leak checks (both
directions), the crash reproduced and then confirmed fixed, the leak reproduced (a real cited
answer from an unattached file) and then confirmed fixed (clean scope-specific refusal), and the
full "Index this file" UI flow through a real browser session — attach an unindexed file, click
"Index file", watch the real `POST /index` → polling → re-resolve, then ask a question answered
correctly and only from that file.

---

## VLM refusal on sensitive images surfaced as a raw JSON error blob

**Symptom (reported by the user, with the exact error text):** indexing a folder containing a
government ID photo (`national_ID_front.jpeg`) failed with `Error code: 400 -
{'error': {'message': "Failed to validate JSON. Please adjust your prompt. See
'failed_generation' for more details.", 'type': 'invalid_request_error', 'code':
'json_validate_failed', 'failed_generation': ''}}` shown verbatim as the failure reason, and the
image was retried and failed three times before giving up.

**Root cause:** `openai_vlm.py::_classify` already special-cases `json_validate_failed` — added
for a real, different, previously-fixed problem: a reasoning-adjacent vision model running out of
its `max_tokens` budget mid-JSON. That case is genuinely fixed by doubling `max_tokens` and
retrying, which is exactly what `_call_with_retries` did here too. But `json_validate_failed`
covers two unrelated failures under one Groq error code, distinguished only by
`failed_generation`: **non-empty** means partial JSON (the truncation case, fixable by more
room); **empty** — exactly what this error showed — means the model wrote *nothing at all*.
Doubling an already-unused token budget cannot produce tokens the model never started writing.
An empty generation for a photo ID (personal identifying information, a face, a document) is
consistent with a hosted provider's safety/content-moderation stop firing before generation
began — plausible, though nothing in Groq's error response confirms it explicitly, so this
remains the best-supported explanation rather than a certainty. Either way, retrying the
identical model/prompt/image three times was guaranteed to fail identically each time, and
whatever eventually got recorded on the job was the raw, unfiltered SDK exception string — a
Python dict repr, not a sentence a user could act on.

**Fix:** `_classify` (`modules/image_analysis/infrastructure/openai_vlm.py`) now reads the
parsed error body off a real `openai.BadRequestError` (`exc.body["failed_generation"]`, and
`exc.code` rather than string-matching alone for the `json_validate_failed` check itself — more
robust than searching the message text, which doesn't reliably contain the code on every SDK
error shape) to split `json_validate_failed` into `"refused"` (empty generation) vs `"truncated"`
(non-empty, unchanged token-doubling behavior). A plain exception with no parsed body (including
this module's own existing tests, which use bare `RuntimeError`s to exercise the string-matching
path) falls back to `"truncated"`, the prior behavior — there's no way to tell the two apart from
text alone, so the fallback stays conservative rather than guessing "refused."

On a `"refused"` classification, `_call_with_retries` fails immediately — no sleep, no further
attempts, doesn't burn the rest of the retry budget on a foregone conclusion — and raises a new
`VLMRefusedError` (chaining the original exception for debugging) with a plain-language message:
names the file, says the model returned nothing with no reason given, names the likely cause
(a hosted safety filter, common trigger examples), states plainly that retrying will not help,
and suggests a concrete next step (switch image analysis provider in Settings, or exclude the
file). This is what now reaches `ImageWorker`'s `error_msg` and, from there, the Library UI's
per-file failure list — replacing the raw provider blob the user originally saw.

**Not changed:** the job-level housekeeping retry (`error_policies.ERR_IMAGE_ANALYSIS_FAILED`,
still retryable) will still attempt this image again later, and will hit the same refusal again,
since nothing about the request changes between job-level attempts. Teaching housekeeping to
respect a tool/stage's own "don't retry this" verdict is a real gap, but a different, larger
change (the job-level retry policy has no visibility into *why* a stage failed today) than what
was asked here.

**Verification:** `tests/unit/test_image_analysis.py` gained 4 tests — classification of a real
`BadRequestError` with empty vs. non-empty `failed_generation`, confirming a plain-body-less
exception still falls back to `"truncated"` unchanged, and an end-to-end
`_call_with_retries` test proving a refusal fails after exactly one attempt (two more queued
"successes" behind it are never reached), sleeps zero times, and raises a `VLMRefusedError`
whose message names the file and contains neither the raw error code nor a dict-shaped blob.
Full existing suite re-run clean: `test_image_analysis.py` 30/30, full unit suite 767 passed, 25
skipped, the same pre-existing environment-dependent failures already documented in this file
(now including the second clean-DB `test_retrieval.py` case this run happened to surface, since
this branch's dev database has real rows in it from this session's own indexing).

---

## Repeated empty-result search retries collapse into one row, not one each

**Symptom (reported with a screenshot):** when the model retried `search` with a different query
after finding nothing -- something the round-budget-exhaustion note in the previous entry showed
happens for real -- the Ask UI grew one permanent "No results found" row per attempt, plus a final
still-spinning row for whichever retry never got a matching result before the turn's tool-round
budget ran out. Four rows for one ongoing "I'm trying to find this" effort read as noisy and
repetitive, not informative.

**Fix:** `groupToolActivity` (`apps/ui/src/features/ask/lib/format-tool-activity.ts`) is a pure,
frontend-only presentation pass -- the underlying `tool_events` stream is untouched (each retry
still needs its own message in the model's own context, so the *data* must stay one entry per
call) -- that collapses a run of consecutive `search` calls into a single displayed row as long as
every call in the run so far found nothing: the moment a call in the streak finds something (or
returns any other outcome, e.g. an "Invalid filter" message), the streak ends and the next call
gets its own row. Two calls simultaneously in flight (the model requesting more than one
`tool_call` in the same round) never merge into each other while both are still unresolved -- only
a *confirmed* empty result licenses folding the next attempt in. The collapsed row shows the
latest attempt's state (so it correctly ends up "running" if the last retry's result never
arrived) plus an attempt count once there's more than one. Also fixed in the same pass: a
retry's blank/whitespace-only query rendered as a bare `""` in the row -- now trimmed and dropped
entirely when there's nothing to show.

**Verification:** `format-tool-activity.test.ts` (new, 8 tests) covers the collapse itself, the
streak-ending-on-success case, the no-merge-while-both-running case, no merging across different
tools, and the blank-query trim. Live-verified by importing the real running module in the dev
server's own console and running it against the exact reported repro data (3 empty results + 1
still-running retry) -- confirmed a single group with `attempts: 4`. `pnpm build`/`lint`/`test`:
clean, 56 tests (8 new).

---

## Ask shows tool use live, the way Claude Code shows a tool call before its result

**Ask:** the chat agent decides per-question whether to call `search` or `propose_organization`,
but the UI gave no sign either way -- a turn that searched and one that answered from small talk
looked identical while streaming, and the user had no way to tell "is it thinking, or is it
looking at my files right now."

**Design:** SSE gained two new frame types, `tool_call`/`tool_result`, and they are **genuinely
live** -- emitted as the chat agent's LangGraph loop actually runs, not synthesized after the
turn completes. `ChatAgent.stream()` now drives LangGraph's own `graph.stream(...,
stream_mode="values")` instead of `graph.invoke()`, reading each step's state for new entries in
a new `ChatState.tool_events` log (written by `chat_nodes.agent` the moment a tool call is
requested, and by `chat_nodes.tools` once it resolves) and turning each into a `ChatStreamEvent`
immediately -- before the model has produced any answer text. Only the final answer's `delta`
frames remain chunked-after-the-fact (unchanged limitation, `LLMClient.stream()` has no `tools`
parameter); everything a tool call does is now real, live progress.

Tool-result summaries are short and structured, never the raw passage/plan text: `search` reports
"Found N results" / "No results found" (from its payload's `sources` count), `propose_organization`
reports "Proposed N folders" -- computed in `chat_nodes.py::_summarize_result`, shape-driven off
the tool's payload rather than its name, so a future tool following the same payload conventions
is summarized reasonably with no new branch.

Frontend: `ToolActivityRow` (`apps/ui/src/features/ask/components/`) renders one row per call --
spinner + a plain-language verb ("Searching your documents") while running, the resolved summary
once it isn't. `search`'s filter arguments (see the previous entry) render as a compact suffix,
e.g. `"vendor contracts" · type: pdf · size ≥ 10MB` (`format-tool-activity.ts`). Deliberately calm:
muted surface, no color-only state, no loud checkmark -- the tool's own icon just stops spinning,
matching the existing "small mark, not a badge" treatment `AskEntry.tsx` already used for a
cancelled turn.

**Verified live against the real backend, and what that surfaced:** end-to-end wiring (SSE frame
parsing, zustand store, rendering) was confirmed with the real backend running -- a turn that
never called a tool correctly showed zero activity rows (`/ask`'s actual SSE trace had no
`tool_call`/`tool_result` frames, and the UI didn't fabricate any). Getting the row into its
*resolved* state required the mock client, temporarily swapped in for `apps/ui/src/lib/api/
index.ts`'s `ask` and reverted immediately after (`git diff` confirmed clean) -- because the
configured model (Groq `openai/gpt-oss-20b`) is not reliably completing tool calls at the default
`GenerationConfig.max_tokens` (1024), returning empty completions instead. That has the shape of
the exact reasoning-token-budget problem already diagnosed and fixed for Organization's
`propose_scheme` above, which Ask's chat agent doesn't yet have an equivalent per-call budget
override for -- see `docs/agentic/chat_agent_plan.md` §7 for the full note. Not fixed here: this
change makes the agent's real behavior visible, including this one, rather than papering over it.

**Verification:** backend -- `tests/unit/test_chat_agent.py` gained 3 tests (a tool_call event
precedes its tool_result which precedes any delta; the search-result and organization-plan
summary shapes). Frontend -- `real-ask.test.ts` (tool_call/tool_result frames parsed as live
events, in call→result→delta order) and `mock-client.test.ts` (same ordering through the mock).
`pnpm build`/`lint`/`test`: clean, 48 tests (2 new). Full backend suite: 764 passed, 25 skipped,
the same 2 pre-existing environment-dependent failures noted throughout this file.

---

## The chat agent's search tool can filter, closing the gap Search Filters left open on purpose

**Ask:** the chat agent's `search` tool (below) let the model decide *whether* to search, but not
*how to narrow it* -- a question like "the PDF I got last week, what does it say" still searched
the whole index by plain text, ignoring the file-type/size/date/folder filter system Search
Filters had just generalized. That feature's own changelog entry said explicitly: *"the backend
needed a discovery API self-describing enough that a future LLM tool-calling integration could
read it and construct a filtered search call itself -- that integration was explicitly out of
scope, only the API needed to be ready for it."* This closes exactly that gap.

**Design:** `search`'s `ToolDefinition` (`modules/agentic/tools/search_tool.py`) is now
**generated from `FILTER_REGISTRY`**, not hand-written -- iterates every field where
`resolves_pre_fusion` is true (excludes `source_type`, which only exists in the registry for
`GET /search/filters`' discovery response and is never a real `Query.filters` entry) and builds
both the JSON-schema `enum` of legal field names and a natural-language description per field
(value type, allowed operators, known values for the one enumerable field) so the model has
everything it needs to construct a correct filter without a second lookup. A field added to the
registry later needs no change here to become usable.

The value-coercion logic (ISO-8601 strings -> `datetime` for DATETIME fields, folder-path
normalization for PATH_PREFIX) previously lived only in `apps/api_shared/wire.py::
parse_filter_clauses`, which is `apps/`-layer code the `modules/agentic` tool must not depend on
(dependencies point inward). Extracted to `modules/retrieval/domain/filter_registry.py::
build_filter_clause`, a modules-layer function both the HTTP route and the chat-agent tool now
call -- one coercion rule instead of two that could drift, and `wire.py`'s version is now a thin
wrapper with identical behavior.

**Failure handling:** the tool validates a requested filter's `field` against its own offered
set *before* constructing a `FilterClause` or calling `RagAnswerer.retrieve()`. A model-supplied
unknown field, disallowed operator, or malformed value (including a `source_type` attempt) comes
back as a plain-text "Invalid filter, search not run: ..." tool result the model can read and
retry from -- not an unhandled exception surfacing through the chat graph's generic "Tool 'x'
failed" path, and not `Query.__post_init__`'s rejection erroring out two calls away from
anything that explains it.

**Verification:** `tests/unit/test_search_tool.py` gained coverage for the registry-driven
definition (offers `extension`/`size_bytes`/`folder`, excludes `source_type`), a valid filter
reaching the search query unchanged, ISO-datetime coercion, and the three rejection paths
(unknown field, `source_type`, malformed shape) never running a search. `wire.py`'s refactor was
verified behavior-preserving directly (`parse_filter_clauses` on a sample JSON payload still
returns the identical `FilterClause`). Full suite: 761 passed (6 more than before this change),
25 skipped, the same 2 pre-existing environment-dependent failures (HF network test; a clean-DB-
dependent retrieval test already documented in this file) unrelated to this change.

---

## Ask becomes a tool-calling agent: search and Organization only run when the model decides they're needed

**Ask:** `POST /ask` ran the full RAG pipeline (condense → relevance-gated search → build
context → LLM) unconditionally, for every message including "hello" -- retrieval was a
precondition the code enforced, not something the model could choose to skip. Make search a
tool the model calls only when a question actually needs the indexed documents, and give it a
second, read-only tool to propose a folder organization from inside a chat, without inventing a
new way to actually move files.

**Design:** full write-up in `docs/agentic/chat_agent_plan.md` +
`docs/agentic/chat_agent_interfaces.md`, reviewed and agreed before any code changed. A second
LangGraph agent (`modules/agentic/application/chat_graph.py`) next to the existing organization
graph -- plain `agent ⇄ tools` loop, no `interrupt()` of its own. Two tools ship: `search` (wraps
a new `RagAnswerer`, extracted from `AnswerService`'s RAG internals, condense/retrieve/build-
context only -- no LLM answer synthesis, no grounding validation, both of which now happen once
on the chat agent's own final text) and `propose_organization` (a thin wrapper over the
existing, unchanged `IOrganizationAgent.plan()`, which was already read-only).

**The one invariant that shaped every other decision:** applying an organization plan must never
become something an LLM decides from chat text. There is no `apply_organization` tool -- full
stop, not a guarded one. `propose_organization` can only ever call `plan()`; the chat agent hands
back a `planId` the same way `POST /organize` already does, and applying stays exactly
`POST /organize/apply` behind a real UI click, entirely outside the tool-calling loop. This was
confirmed with the user explicitly before implementation, since it's the one place a wrong call
would have real consequences (moved files).

**Multi-search citation collisions:** each `search` call numbers its own results `[1]..[n]`
locally, so a second call in the same turn would otherwise mint a colliding `[1]`. Resolved by
having the `tools` graph node globally renumber markers as results come in
(`modules/agentic/domain/citation_pool.py`), rewriting both the tool-message text the model sees
and the turn-wide citation pool -- so the model always sees non-colliding numbers no matter how
many times it searches, and grounding validation at the end of the turn checks against that one
pool.

**Other pieces:** `LLMCapabilities.supports_tools` stopped being a hardcoded `False` --
`OpenAICompatibleClient` now sends `tools=`/`tool_choice="auto"` and parses `tool_calls` back
(Groq and Ollama both speak OpenAI-compatible function calling under the same SDK already in
use); `GenerationConfig.supports_tools` is the operator-set truth (`for_ollama()` defaults it
off, since many small local models don't handle function-calling reliably -- that model
configuration falls back to today's always-search behaviour). The shared `PlanRegistry`
(`modules/agentic/application/plan_registry.py`) replaces `apps/api/routes/organize.py`'s old
module-private `_plans` dict, so a plan proposed from chat is applicable through the exact same
`POST /organize/apply` the Library "Organize" button already uses -- one mutation path, reached
two ways, not two. `ChatStore` gained an additive `pending_action` column
(`ALTER TABLE ... ADD COLUMN IF NOT EXISTS`, per this file's own note above on why
`CREATE TABLE IF NOT EXISTS` can't do that) so a chat-proposed plan's card survives a reload.
Both desktop's `/ask` and cloud's `/ask` now go through `IChatAgent`; cloud's chat agent is built
with `organization_agent_factory=DISABLED` since a tenant has no local filesystem to organize
(same reason cloud's `/organize` has always stayed analysis-only).

**Known limitation, by design:** the chat agent's `stream()` chunks an already-finished answer
word by word rather than streaming real provider tokens mid-turn -- `LLMClient.stream()` has no
`tools` parameter, so a tool-calling turn cannot be token-streamed through the current port. The
frontend does not yet render `pendingAction` from the `done` SSE frame as a clickable plan card
(existing fields are unaffected; `pendingAction` is simply not read yet) -- backend and the
existing `/organize/apply` + `ApplyOrganizationDialog` are unaffected and already work.

**Verification:** `RagAnswerer`'s extraction preserved `AnswerService`'s existing test suite
unchanged (169 tests) plus two tests updated for the new module boundary (a streaming-refusal
persistence-timing fix and one white-box test retargeted at `RagAnswerer`). New tests:
`test_openai_compatible_client.py` (tool-call request/response shape, malformed-argument
degradation), `test_search_tool.py`, `test_propose_organization_tool.py`, `test_chat_agent.py`
(greeting never searches; a document question searches once and cites; two searches in one turn
get non-colliding markers; propose_organization surfaces a pending action and the fake
organization agent's `execute()`/`undo()` are structurally unreachable, proving no apply path
exists; the round budget bounds the loop; the exchange persists), `test_chat_store.py` (pending
lifecycle survives, unaffected). Backend isolation check
(`api_cloud loaded: False` when only `apps.api.main` is imported) still passes. Full suite: 732
passed, 20 skipped, the same 1 pre-existing environment-dependent failure (Hugging Face network
test) unrelated to this change.

---

## Custom Search Filters generalized into an extensible, multi-criteria, LLM-tool-ready system

**Ask:** the file-extension-only filter shipped earlier (below) needed to grow to cover file size,
date modified/indexed, and folder/location, without hardcoding a new query param + `Query` field
+ `MetadataDB` method for every future criterion. A second, explicit requirement: the backend
needed a discovery API self-describing enough that a future LLM tool-calling integration could
read it and construct a filtered search call itself — that integration was explicitly out of
scope, only the API needed to be ready for it.

**Design:**
- `modules/retrieval/domain/filter_registry.py` (new) — `FILTER_REGISTRY`, the closed vocabulary
  of what Search can filter on: `extension`, `size_bytes`, `last_modified`, `indexed_at`,
  `folder`, `source_type`. Each entry names its value type, allowed operators, and (for enumerable
  fields) an options resolver.
- `modules/shared/schemas.py` — `Query.extensions` **removed outright** (not deprecated; its only
  consumer was this repo's own frontend, updated in the same change) and replaced by
  `Query.filters: list[FilterClause] | None`. `FilterClause(field, operator, value)` validates
  itself against `FILTER_REGISTRY` at construction (unknown field, disallowed operator, or a
  malformed value shape all raise `ValueError`) — the same "closed vocabulary, never trust a raw
  external string" precedent `agentic/domain/path_safety.py`'s `validate_move` already established
  for filesystem paths.
- `MetadataDB.list_job_ids_by_extensions` → generalized `list_job_ids_matching(filters)`, which
  builds one parameterized `WHERE ... AND ...` from every pre-fusion clause at once. A field's
  column name comes only from a fixed `_FILTER_COLUMN_BY_FIELD` whitelist in the Postgres
  implementation, never from the clause's own field string — a second, independent whitelist on
  top of `FilterClause`'s own registry check.
- `HybridSearchService._resolve_extensions` → `_resolve_filters`, same shape, same intersection
  with `job_ids` scoping via the existing `_intersect_optional`. `source_type` stays completely
  outside this mechanism (it lives on the chunk, not the file, and keeps its own dedicated
  `Query.source_type` field and existing post-fusion `_filter_by_source_type`) — it's listed in
  `FILTER_REGISTRY` (`resolves_pre_fusion=False`) purely so the discovery endpoint presents one
  unified view; a `FilterClause` naming it that reaches `Query.filters` is rejected.
- New `GET /search/filters` (both desktop and cloud routes; shared response types in
  `apps_shared/wire.py`) — self-describing per field (name, value type, operators, options),
  mirroring the existing `GET /ollama/recommendations` "self-describing option" convention. This
  is the piece meant for a future LLM tool wrapper; no tool-calling integration was built.
  `GET /search`'s wire format moved from one query param per filter type (`extensions=...`) to a
  single JSON-encoded `filters=[{"field","operator","value"}, ...]` param, parsed by the new
  shared `apps_shared/wire.py::parse_filter_clauses` (also handles ISO-8601 → `datetime` coercion
  for date fields and folder-path normalization, reusing `discoverer/domain/hashing.py`'s
  `normalize_folder_prefix`, extracted from `indexing.py`'s previously-local `_normalized_prefix`
  so folder filtering matches the exact same rows Library's folder removal/counts already do).
- Frontend: `FileTypeFilter.tsx` → `SearchFiltersPanel.tsx`, which renders itself from
  `GET /search/filters`'s response (checkboxes for `string_enum`, min/max inputs for `integer`,
  date-range inputs for `datetime`, a folder picker sourced from Library's own store for
  `path_prefix` — there's no first-class folder entity server-side) instead of hardcoding which
  fields exist. `search-store.ts`'s `fileTypeFilters: Set<FileTypeCategory>` →
  `activeFilters: FilterClause[]`.

**Fixed during verification:** sending a `source_type` clause through `filters` on the wire (e.g.
`?filters=[{"field":"source_type",...}]`) 500'd instead of 400ing — the guard against it lived in
`HybridSearchService._resolve_filters`, which runs *inside* `search()`, outside every route's
`Query(...)`-construction `try/except`. Moved the check into `Query.__post_init__` itself, which
already runs inside that `try/except` for every caller, so the mistake now surfaces as a clean
400 at the same point every other malformed filter already does; `_resolve_filters` keeps its own
copy of the check as defense in depth. Also found live: `KNOWN_SEARCH_EXTENSIONS` (used indirectly
via the `extension` registry entry) was missing bare `doc` (only had `docx`) from the earlier
file-type-only work — already fixed and regression-tested before this generalization.

**Verification:** full backend unit suite (`pytest tests/unit`, run against a scratch database —
`test_postgres_license_store.py`'s fixture does `DELETE FROM omni_balance` on whatever DB
`METADATA_DATABASE_URL` points at, which is exactly what wiped the dev Omni balance earlier in
this branch's history when run against the live DB directly) — 722 passed, only the pre-existing,
unrelated collection-scope errors this file already documents. New/updated test files:
`tests/unit/test_search_filters.py` (registry + `FilterClause` validation + the
pre-fusion/post-fusion split + the source_type-in-filters guard, both at `Query` construction and
inside `_resolve_filters`), `tests/unit/test_file_type_filter.py` (rewritten for the generic
mechanism through the `extension` field), `tests/unit/test_search_route.py` (JSON `filters` param
parsing, the malformed-JSON/unknown-field/source_type-in-filters 400 cases, the `/search/filters`
discovery response shape). Frontend: `pnpm build && pnpm lint && pnpm test` clean (46 tests).
Manually verified live against the real `omnifile-interview-demo` corpus (indexed via the actual
backend, real Ollama embeddings): `size_bytes`, `last_modified`, and `folder` filters each
narrowed results to exactly the expected files (cross-checked against the real `metadata` table
rows); `extension` + `size_bytes` combined correctly intersected; the browser UI's filter panel
rendered every field with the correct control type and fired the right `filters` query string on
interaction.

---

## Custom Search Filters -- filter Search results by file type (PDF/Word/Images/...)

**Ask:** let users narrow Search to specific file types (one or more at once) instead of always
searching the whole index.

**Design:** `Query.extensions` (lowercase, undotted extensions, e.g. `["pdf", "docx"]`) resolves to
a `job_id` set (`MetadataDB.list_job_ids_by_extensions`, new) and then a `vector_id` set
(`ChunkStore.get_vector_ids_by_jobs`, already existed for Ask's `job_ids` scoping) **before**
retrieval/fusion runs -- the same mechanism the scoped-Ask feature already built, not the
post-fusion `source_type` filter's pattern (see `docs/retrieval.md`, which explains why extension
filtering doesn't share `source_type`'s constraint: extension is known per-file up front in the
permanent `metadata` table, so there's no reason to filter after fusion the way `source_kind`
-- only resolvable per-chunk -- has to). When both `job_ids` and `extensions` are set on the same
`Query`, `HybridSearchService` intersects the two resolved vector-id sets rather than one
overriding the other.

Categories (PDF/Word/PowerPoint/Spreadsheet/Text/Images) are a frontend-only concept
(`features/search/lib/file-type.ts`'s `TYPES`/`CATEGORY_EXTENSIONS`, extended with a `category`
field this change) that expands to raw extensions before the request is built; the backend only
ever matches extensions. Audio/Video is shown in the filter, disabled with a tooltip -- not
omitted -- since no extractor for those formats exists yet
(`modules/shared/common.py::SUPPORTED_EXTENSIONS`); a user with such files should see it's a known
gap, not wonder why the option is missing.

Replaces the old Documents/Images tabs (`SourceTypeTabs`, deleted) on the Search page -- the new
filter's "Images" category subsumes what that distinguished for Search's UI. The backend's
`source_type`/`_filter_by_source_type` mechanism itself is untouched (unused by Search now, but
left in place).

**Fixed during verification:** `KNOWN_SEARCH_EXTENSIONS` (the backend's extension allowlist)
initially listed `docx` but not bare `doc`, even though the frontend's "Word" category always
expanded to both -- found live by actually selecting "Word" in the browser, which 400'd. Fixed by
adding `doc` to the allowlist; regression-guarded by
`tests/unit/test_file_type_filter.py::test_bare_doc_is_a_known_extension`.

**Verification:** new unit tests at every layer (`tests/unit/test_file_type_filter.py`,
`test_search_route.py`, `file-type.test.ts`, `SearchPage.test.tsx`); full existing suite re-run
clean (no new failures beyond the two documented pre-existing clean-DB failures in
`test_retrieval.py`). Manually verified against the real `omnifile-interview-demo` corpus (indexed
live, real Ollama embeddings): PDF-only, Word-only, PDF+Word together, Images-only, and CSV-only
filters each returned exactly the matching files and nothing else; Audio/Video confirmed inert (no
request fires) with its tooltip showing.

---

## Image-caption content gated out of Ask despite being the right passage

**Symptom:** asking about an indexed image ("what about the kittens", following up on "the cat
image") got "I don't know based on the indexed documents", even though `GET /search` for the same
text ranked the image's caption ("Five kittens sitting in a wicker basket") #1.

**Root cause:** the passage *was* retrieved — the relevance gate (`docs/security/
RETRIEVAL_RELEVANCE.md`) rejected it. `ms-marco-MiniLM-L-6-v2` scores a short, single-sentence VLM
caption noticeably lower than it scores prose, even when it's the correct answer: measured live,
the caption scored -6.48 against the actual condensed follow-up query text ("What about the image
of kittens mentioned in the context?"), under the shared `min_relevance = -4.0` floor, while a
genuinely unrelated passage in the same candidate pool scored -7.34.

**Fix:** `min_relevance` stays at -4.0 (verified load-bearing: raising the global floor to -6.5
first was tried and reverted — it let previously-and-correctly-excluded text passages, `-4.10` /
`-4.55` from `test_keyword_queries_are_not_wiped_out`'s own measured data, back in). Instead, a
**second, image-specific floor** (`RetrievalConfig.image_min_relevance = -7.0`) applies only to
`SearchResult.source_kind == "image"` results (`HybridSearchService._floor_for`) — the same kind of
per-content-shape calibration the existing keyword-vs-question floor already established, just
keyed on source kind instead of query phrasing. Text passages are completely unaffected.

**Also switched the desktop embedding model** to `BAAI/bge-small-en-v1.5` (via the download-with-
progress feature above) — same size class as the previous `all-MiniLM-L6-v2` default, better
retrieval quality. Confirmed live: `all-MiniLM-L6-v2` never surfaced the kittens caption at all
(outside the top 10) for "tell me about the cat image" — the caption's caption text never says
"cat", only "kittens". `bge-small-en-v1.5` ranks the caption #1 for "cat", "kittens", and "what
about the kittens" asked directly (cosine 0.58/0.76/0.74). The exact condensed multi-turn phrasing
("tell me about the cat image") still doesn't surface it within the fused candidate pool in this
specific 3-file corpus — a separate, deeper limitation (a lone one-sentence caption competing
against two much larger structured PDFs whose prose literally contains the word "image" many
times, in RRF fusion over a small candidate pool) than either fix here addresses; widening
`RetrievalConfig.rerank_candidates` is the natural next lever if this recurs, not attempted here
since it wasn't part of what was asked.

**Verified:** `tests/unit/test_relevance_gate.py` gained
`test_image_captions_get_their_own_more_permissive_floor` (the caption passes, a text passage at
the identical score doesn't) and `test_a_text_passage_at_an_image_caption_score_is_still_gated`;
all 16 tests in that file pass, including the two that caught the reverted global-floor attempt.
Live: replayed the exact failing conversation — the "dog image" follow-up (already working)
unaffected; "the kittens" follow-up now passes 2 citations through the gate instead of 0 (still
not the exactly-right one for this corpus, see above, but a measured improvement, not a regression).

---

## Download-with-progress for local (sentence-transformers) embedding models

**Ask:** type a Hugging Face model name into Settings' embedding "Model" field with the "local"
provider selected, and see it download with a real progress bar — the same experience already
built for Ollama models, but the local embedding provider had nothing: no way to tell if a typed
model was already cached, and no way to fetch it except letting the next indexing run block on a
silent first-use download.

**Design:** `IModelRegistry` (list/pull a registry's models) already existed for exactly this,
with Ollama as its one adapter — this adds a second, `HuggingFaceModelClient`
(`modules/model_management/infrastructure/huggingface_model_client.py`), so nothing about the
port, the routes' shape, or the frontend polling pattern is new, just a different backend. Pull
progress reuses `app.state.model_pull_status` (the same dict Ollama pulls already populate — HF
repo ids always contain a `/`, Ollama tags never do, so the two key spaces can't collide).

Getting real byte progress without fighting `huggingface_hub` internals: `snapshot_download`'s own
docs say its `tqdm_class` override isn't propagated to each individual file's download, so a
single "0% → 100%" jump was the honest alternative there. Instead, `HfApi.model_info(...,
files_metadata=True)` lists every file and its size up front, and each is pulled individually via
`hf_hub_download`, reporting cumulative `completed_bytes` after every file finishes — coarser than
true byte-level progress but real, not synthetic.

**Not downloading everything in the repo, on purpose:** a repo's total size is often mostly
alternate-runtime export formats (ONNX/OpenVINO/TensorFlow/TorchScript/CoreML) a plain PyTorch
sentence-transformers load never touches — confirmed live, `all-MiniLM-L6-v2` is a ~977MB repo but
only ~92MB of it is ever actually loaded. `_wanted_files` filters those out (plus preferring
`model.safetensors` over a duplicate `pytorch_model.bin` when both exist), so a click here doesn't
silently pull several hundred extra MB nothing will load. Downloads land in `huggingface_hub`'s own
shared cache — the same one `LocalEmbeddingService`'s `SentenceTransformer(model_name)` reads from
— so a model pulled through this UI is found already-cached, not re-fetched, the first time it's
actually used for embedding.

**Frontend:** `LocalModelPicker` mirrors `OllamaModelPicker` exactly (installed badge / download
button / live progress bar / failed-with-retry), rendered next to the embedding Model field when
`provider === "local"`, the same place the Ollama version already renders for `provider ===
"ollama"`.

**Verified:** unit tests for the file-filtering logic and the registry client (`list_installed`,
`model_exists`, `pull` — success, unknown-repo, and mid-download-failure paths — all against a
mocked `huggingface_hub`, no real network in CI). Live: listed real cached models, pulled a
not-yet-cached model over the actual running backend and polled it to completion (progress climbed
monotonically to 100%), confirmed a bad/nonexistent repo name fails cleanly with `done: true` and a
readable error rather than hanging, and confirmed the pulled model loads correctly through
`LocalEmbeddingService` afterward with no re-download.

---

## Ask/Search split on an embedding-settings change: two root causes, one boot-time guard

**Symptom:** `GET /search` returned correct, relevant results for a query, but the identical
question through `POST /ask` answered "I don't know" / hallucinated — reproduced live: search
found `OmniFile_SRS.pdf` at 99%+ relevance for "what is omnifile", Ask returned nothing.

**Root cause #1:** `update_embedding_settings` (`apps/api/routes/settings.py`) rebuilds
`app.state.search_service` after a live embedding-model change, but never rebuilt
`app.state.answer_service` — which captures its `search_service` collaborator once, by reference,
at construction (`AnswerService.__init__`). `GET /search` reads `app.state.search_service` fresh
every request; `POST /ask` uses the orphaned old `AnswerService`, still holding the pre-change
`HybridSearchService` (wrong embedder dimension against the now-current `vectors` table — silently
swallowed by `_run()`'s broad except — and a BM25 corpus frozen from before the switch). Fixed by
adding the same `_rebuild_answer_service(request)` call the LLM/VLM handler already makes.

**Root cause #2 (the actual mechanism behind this specific occurrence):** boot-time dimension
resolution (`main.py::_resolve_vector_dimension`) trusted whichever dimension the live `vectors`
table physically was, with no way to notice it had drifted from the persisted embedding
provider/model — so a process that started after the table and the persisted settings had gone
out of sync (e.g. a settings write that updated the row without the table ever being resized)
silently built a mismatched embedder/vector_store pair from the very first request, no live
settings change required. **Fix:** `PersistedSettings` gained `embedding_dimension` (new column,
`ALTER TABLE ADD COLUMN IF NOT EXISTS` — `CREATE TABLE IF NOT EXISTS` cannot add it to an existing
table), written by `_persist_current_settings` from `app.state.vector_store.dimension` on every
settings save. Boot now compares this against the table's real column width: matching is a no-op;
drift on an **empty** table self-heals (the same `ALTER TABLE ... TYPE vector(N)` the live
`/settings/embedding` path already performs); drift on a **non-empty** table refuses to start
(`EmbeddingDimensionDrift`) with an actionable message, rather than silently serving `POST /ask`
with a pipeline that can never find anything.

**Verification:** `tests/unit/test_vector_dimension_reconciliation.py` (new) — no-table, matching,
empty-table-heals, non-empty-table-refuses. Live: killed and restarted the backend after fixing
the underlying drift, confirmed no `EmbeddingDimensionDrift` at boot, then re-ran the exact
reported query end-to-end — real, correctly-cited answer.

---

## Ask about specific files or folders (scoped chat)

**Ask:** let the user attach specific files/folders to a chat (Browse button or drag-and-drop)
and restrict that chat's answers to only those documents, instead of the whole index.

**Design:** reused existing identity/metadata end to end rather than adding a second
file-tracking concept — `MetadataDB.get_by_path`/`list_job_ids_by_path_prefix` resolve a raw
picked/dropped path to job_ids (new `POST /ask/scope/resolve`), and `ChunkStore.
get_vector_ids_by_jobs` (new, batched) resolves those job_ids to vector ids. `Query.job_ids`
carries the scope into `HybridSearchService`, which resolves it to `allowed_vector_ids` and pushes
that into **both** `DenseRetriever` (SQL `WHERE vector_id = ANY(...)`) and `BM25Retriever`
(pre-sort candidate filtering) — filtered before RRF fusion, not after, unlike the existing
`source_type` filter's post-fusion pattern. A scope that resolves to zero results returns `[]`
with no fallback to the unscoped index, which lets `AnswerService`'s existing unconditional
empty-retrieval refusal (see `docs/CHANGELOG.md`'s grounding-hardening entry) give scope-specific
wording ("the N attached files don't contain enough information...") instead of the generic
"don't know" — still never calling the LLM. When the scope does return something, a scoped prompt
variant (`PromptBuilder`'s `_SCOPED_SYSTEM_PROMPT`) names the attachment explicitly so a refusal
reads as "these files don't answer this" rather than "nothing is indexed at all". Desktop-only —
`apps/api_cloud` untouched, since there's no local filesystem to browse/drop from on a Drive-backed
deployment.

**Frontend:** `useAttachmentsStore` (not persisted, not keyed by chat id — a transient scope for
whatever's about to be asked next, same lifetime as the draft question text) backs a chip row
above `AskComposer` with a live "Asking about: N items" indicator, a Browse dropdown
(`platform.selectFiles()`/`selectFolder()`, already existed), and drag-and-drop via
`PlatformAdapter.onFilesDropped()` (Tauri's `getCurrentWebview().onDragDropEvent`, since
`dragDropEnabled` intercepts the OS drop before any DOM `drop` event fires; a no-op on the web
adapter — `PlatformCapabilities.canDropFiles` gates the UI).

**Drop-zone polish (ChatGPT-style):** `onFilesDropped` reports the full drag lifecycle now
(`FileDropEvent`: `"enter" | "leave" | "drop"`, not just the final drop — Tauri's own event
already carries this, "over" is the one step deliberately not forwarded, since it fires
continuously on every pointer move and nothing here needs it). A single subscription
(`useFileDropZone`, owned by `AskPage` — subscribing twice would add a dropped file twice) drives
a dimmed/blurred full-pane overlay (`AskDropOverlay`) the instant a drag enters the window, not
just on drop, plus a subtle accent-ring highlight on the composer itself. Two motion layers, both
using the shared calm-motion tokens (`lib/motion.ts` — no bounce/overshoot, same character as
every other overlay in the app): the backdrop is a plain fade (scaling a full-pane element would
read as the page itself moving), the drop-zone card uses the existing (previously unused)
`scaleIn` variant so it reads as a distinct object arriving.

**Verified:** new unit tests for pre-fusion scope filtering in dense/sparse/hybrid, the hard-refusal
path (LLM never called), the scoped prompt variant, and unscoped-behavior-unchanged regressions
(`tests/unit/test_retrieval.py`, `tests/unit/test_generation.py`, all passing against a clean
database). Live-checked against the real backend: `POST /ask/scope/resolve` correctly resolves an
exact file, a folder, and a nonexistent path; `POST /ask` scoped to a file that doesn't contain the
answer hard-refuses without an LLM call; scoped to the *wrong* file for a query a *different*
indexed file could have answered also correctly refuses rather than leaking that other file's
content; unscoped `/search` and `/ask` unaffected.

---

## License redemption toasts didn't look like errors, leaked the internal license_id, and left a rejected key sitting in the box

**Symptom** (feedback after the fix above): error and success toasts looked
identical except for the icon (no color cue); the "already redeemed"
message echoed the raw `license_id` back at whoever was holding the key;
and after a rejected redemption the key stayed in the input box instead of
being cleared like a successful one.

**Fix:**
- `components/ui/sonner.tsx`: enabled sonner's built-in `richColors` prop
  -- every toast in the app now gets a colored background/border matching
  its type (green success, red error, amber warning), not just this one
  card's toasts.
- `LicenseAlreadyRedeemedError`'s message (`modules/licensing/contracts/
  license_store.py`) is now the generic "This license key has already
  been redeemed." -- `license_id` stays on the exception as an attribute
  for server-side logging, but never reaches the HTTP response body.
- `OmniBalanceCard.tsx`: `setKey("")` moved into a `finally` block so the
  input clears on a rejected redemption too, not only a successful one.

**Verification:** `pnpm build`/`pnpm lint` clean; confirmed live via the
running app -- error toast renders with `data-type="error"` and a red
background/border, the already-redeemed toast reads "This license key has
already been redeemed." with no id, and the input is empty after both a
malformed-key and an already-redeemed attempt.

---

## Redeeming an already-used license key silently showed a second "success" toast

**Symptom:** redeeming the same license key twice (e.g. testing with a key
already used, or retrying after a UI hiccup) topped up the balance only
once (correct) but showed "License redeemed" both times -- there was no
way to tell a genuine first redemption from a no-op repeat.

**Root cause:** `PostgresLicenseStore.redeem` treated "this license_id was
already in `license_redemptions`" as a benign idempotent retry -- the
`INSERT ... ON CONFLICT DO NOTHING` found no row, so it just returned the
unchanged balance instead of signaling anything different happened. That
made sense for surviving a dropped network response after a real success,
but it also silently swallowed the actually-interesting case: a key that
was already redeemed (by this install earlier, or possibly by someone
else if the key leaked) being submitted again.

**Fix:** `redeem` now raises `LicenseAlreadyRedeemedError`
(`modules/licensing/contracts/license_store.py`) when the `INSERT` found
no row, instead of returning silently. Both `POST /license/activate`
routes (`apps/api`, `apps/api_cloud`) catch it and return 409, distinct
from the 400 an invalid/malformed key already returns. No frontend change
was needed: `real-license.ts`'s `asJson` already throws on any non-2xx
response using the server's `detail` message, and `OmniBalanceCard.tsx`
already routes that into an error toast -- it was only ever getting a 200
to work with before.

**Verification:** `tests/integration/test_omni_licensing.py` --
`test_redeeming_the_same_key_twice_is_rejected_and_not_double_credited`
(store-level: second call raises, balance stays at one redemption's worth)
and `test_activate_route_rejects_a_second_redemption_of_the_same_key`
(route-level, via a minimal `FastAPI` app mounting only the licensing
router -- see that test's own docstring for why it deliberately does NOT
use `omnifile.apps.api.main.app`: that app's lifespan starts a real,
always-polling `TextIndexingEngine` against the shared test database with
no shutdown/teardown, which raced and failed unrelated pipeline tests
elsewhere in the suite the first time this was tried).

---

## Organization hardened: token-aware batching, explicit retry, canonical taxonomy

**Ask:** production-harden Organization against the defects a diagnostic
benchmark surfaced. The benchmark itself was throwaway and has been removed;
these are the fixes it justified.

**Symptoms measured against a real provider (Groq, `openai/gpt-oss-120b`):**

1. **Every batch truncated at the shipped defaults.** `GenerationConfig.max_tokens`
   is 1024 and Organization shared it with Ask. The default model is a
   *reasoning* model whose chain-of-thought consumed the entire budget before
   any JSON was emitted — so even a 19-file batch returned
   `finish_reason="length"`, and the whole run silently degraded to grouping by
   file extension. Measured threshold: 1024 → 2/2 batches truncated (1 folder);
   2048 → 1/2 (5 folders); 4096 → 0/2 (22 folders).
2. **Oversized requests lost their files.** A 60-file batch with summaries
   requested ~10,259 tokens against an 8,000 TPM tier and was rejected with
   HTTP 413 *before processing*. The batch was dropped; its files were never
   organized and nothing recorded them.
3. **Files vanished from the plan.** One run placed 59 of 79 files — the model
   simply omitted 20 from its reply and nothing reconciled the answer against
   the question.
4. **Non-repeatable output.** Three identical runs produced 18/25/26 folders,
   with only 25% of files landing in the same folder each time, plus invented
   dump folders (`Unsorted`, `Review`, `Uncategorized`) that the prompt
   explicitly forbade, and split categories (`HR/Recruiting` vs
   `HR/Recruitment`, `Legal/Contracts` vs `Legal/Agreements`).
5. **Document length had no effect.** The same document at 260 and 54,000
   characters produced byte-identical predictions in every run, because
   `metadata.summary` holds only the first ~500 characters and the prompt then
   truncated that to 300.

**Root causes:** one shared output budget for two different jobs; a fixed
file-count batch size in a system whose entries vary by an order of magnitude;
no failure policy at all (`KeyRotator` is round-robin *load spreading*, not
retry, and the OpenAI SDK's own `max_retries=2` does not apply to 413); no
reconciliation of the reply against the batch; unrestricted model authority over
final folder names; and a content window fixed by the summary field's length.

**Fix:**

- **`config/agent.py` → `ProviderLimits`.** Output budget, per-request ceiling,
  tokens/requests per minute, retry count and backoff are now configuration, not
  provider assumptions. Presets: `for_local()` and `for_constrained_tier()`.
- **`application/batching.py` (new).** Batches are sized by estimated token cost
  against a computed budget, not by file count. `batch_size` became a ceiling.
- **`application/llm_policy.py` (new).** Explicit outcomes: rate-limited →
  backoff (honouring `Retry-After`) and retry; too-large → **split** and retry
  both halves; truncated → **split** (a shorter reply is the actual fix);
  malformed → one more sample, then stop. Every path ends in a recorded
  `BatchResult` that still carries its files. Optional `RateLimiter` paces
  requests inside a rolling window.
- **Reply reconciliation.** `_send_batch` diffs the model's answer against the
  batch it was given; omitted files come back as unclassified.
- **File-completeness guarantee.** `plan_moves` asserts
  `scanned == moves + review`, and adds any unaccounted file to the review lane
  with a loud warning rather than letting it disappear.
- **`config/organization_taxonomy.py` (new) + `domain/taxonomy.canonicalise`.**
  The model classifies; a canonical taxonomy decides what the folder is called
  (exact → alias → fuzzy → fallback). Aliases cover what stemming provably
  cannot (`CV` → Computer Vision, `LLM` → Large Language Models). Generic dump
  names are rejected outright. Anything reaching the fallback is forced to
  `unknown` confidence so it is **left in place**, not moved into an
  `Unclassified/` folder. An empty taxonomy (`emergent_taxonomy()`) restores the
  previous behaviour, so adopting this is a data decision.
- **Determinism.** Classification runs at `temperature=0` (Ask keeps 0.2), and
  folders and their members are sorted. Measured: run-to-run file stability went
  from **25% to 100%** on a 24-file slice, with identical folder sets.
- **Wider, bounded input.** `_content_excerpt` extends the stored summary with
  the file's first few chunks *from the existing index* — no re-extraction —
  under `content_chars_per_file`. More relevant information, not more raw tokens.
- **Observability.** `CallMetrics` reports LLM calls, retries, batch splits,
  rate-limit hits, truncations, failed batches, token totals and duration.
  Exposed on `/organize` and logged. Counts only: no filenames, no content.
- **DI semantics.** `build_organization_agent` gained a `DISABLED` sentinel so
  "explicitly off" is expressible; `None` still means "build the default", so no
  existing caller changes. This footgun had silently turned an evaluation
  control condition into the treatment condition.

**Verification:** `tests/unit/test_organization_resilience.py` (51 tests) covers
error classification, retry/backoff/split, rate limiting, token-aware batching,
canonical mapping, dump-folder rejection, determinism, content widening, file
completeness, observability and DI semantics — plus a dedicated leak test that
the widened content field does not reintroduce path disclosure. Full unit suite:
**501 passed**, the 2 documented pre-existing `test_retrieval.py` failures, 20
skipped. `pnpm build` / `lint` (0 errors) / `test` (23) pass. Live validation on
a 79-file corpus: 27 canonical folders, zero invented names, 76 moves + 3 review
= 79 scanned.

**Known limitation:** determinism was verified at `temperature=0` on one model.
Providers do not guarantee bit-identical sampling even at 0, so the canonical
taxonomy — not the temperature — is what actually bounds folder-name variance.

---

## Organization proposes a real hierarchy, and stops moving what it isn't sure about

**Ask:** turn Organization from a flat file-mover into a hierarchical one —
`AI/Computer Vision`, `Personal/IDs`, `Work/Reports` — derived from the user's
own corpus, over subfolders as well as the top level, without destroying
structure the user already built.

**Symptoms found while implementing it:**

1. Organization intermittently returned `"PDF files"` — the group-by-extension
   fallback — for a corpus it had grouped semantically a moment earlier. A
   stray-brace parsing bug was fixed for this previously and was real, but it
   was not the only cause.
2. `AgentConfig.recursive` was `False` and **no caller could override it**:
   `IOrganizationAgent.plan()` defaulted the parameter to `False`, so the
   config value was unreachable. Recursion existed in code and was dead.
3. Undo stopped working after a backend restart, even though the files had
   really moved.

**Root causes:**

1. The output side, not the input side. `GenerationConfig.max_tokens` is 1024
   and the reply must name every file's id, so output length grows with the
   file count and truncates somewhere past ~150–250 files — inside the old
   `max_files = 200` cap. A truncated reply is unparseable JSON, and
   `_json_object` correctly returned `None` for it, which was indistinguishable
   from the model simply answering badly. `Answer.finish_reason` was already
   being returned by `OpenAICompatibleClient` and thrown away.
2. A `bool = False` default on the port, shadowing the config.
3. The only record of an applied run was the LangGraph `MemorySaver`, which is
   process-local. Correct for an *unapplied* plan (worthless after a restart);
   wrong for an applied one.

**Fix:**

- **Hierarchy.** `SchemeFolder.name` is now a relative path
  (`"AI/Computer Vision"`), expanded to nested directories in `plan_moves`.
  `_sanitize_folder` — which achieved its safety by stripping every separator —
  is replaced by `domain/path_safety.sanitize_folder_path`, which splits on
  both separators, validates each component in isolation, and rebuilds from the
  survivors. It refuses absolute paths, drive letters, UNC paths and any `..`
  component outright (matching `validate_move` rather than silently rewriting
  `AI/../../etc` into `AI/etc`), and rejects Windows reserved device names.
- **Batching.** `propose_scheme` now classifies in `batch_size` chunks, telling
  each batch which categories earlier ones established. `finish_reason ==
  "length"` is detected and reported as its own warning instead of degrading
  silently, and one failed batch no longer costs the whole run. `max_files`
  raised 200 → 2000 now that a single request no longer has to hold every file.
- **Confidence.** Every folder carries `high`/`medium`/`low`/`unknown`; anything
  below `min_move_confidence` is surfaced as "needs review" and **left in
  place**. The extension fallback is `unknown` throughout, so it now informs
  rather than executes. A *missing* confidence field means `high`, not
  `unknown` — absence of a signal is not evidence of a weak one, and
  organization that silently does nothing is a worse failure than organization
  acting on its best guess.
- **Preserving existing structure.** `scan_folder` walks explicitly (visited-set
  against symlink loops, depth cap, excluded directories, hidden files skipped)
  and collects the user's own folder names, which are fed to the model as naming
  vocabulary. `plan_moves` freezes any file already filed under a folder that
  matches — or is a descendant of — its proposed category, compared on a
  stemmed key so `Machine Learning` satisfies `machine learning`. Without this,
  recursion proposes a first-level folder for every file in every subtree,
  passes every containment check, and flattens the tree completely.
- **Deterministic taxonomy shaping** (`domain/taxonomy.py`). Duplicate-name
  merging, small-leaf folding and ordering moved out of the system prompt and
  into pure functions. ~15 lines of prompt asking the model to normalise
  `Recommender System`/`Recommender Systems` are gone: a prompt can be ignored,
  a pure function cannot, and across batches the model has no way to be
  consistent because it never sees the other batch. Reuses the same
  `nltk.PorterStemmer` the BM25 retriever already uses — no new dependency, and
  no suffix rule turns `recommendation` and `recommender` into the same string.
- **Durable history.** New `organization_runs`/`organization_operations` tables
  behind `IOperationHistory`, recorded after a successful apply, so undo
  survives a restart (`POST /organize/undo` now accepts `runId` as well as
  `planId`). The adapter connects lazily — an eager connect in the factory cost
  a full 30s pool timeout per agent on a machine with no database.
- **N+1 removed.** `_index_metadata` was `list_job_ids_by_path_prefix` plus
  `get_by_job_id` per result — 201 queries at the old cap against a
  10-connection pool, the same shape as the N+1 that previously took the backend
  down. Now one prefix query plus `MetadataDB.get_many_by_job_ids`.
- **UI.** `OrganizationTree` renders recursively with confidence badges; a
  summary bar shows files scanned / folders proposed / files to move / already
  filed / need review. The apply dialog now counts folders at every level and
  takes its file count from the server's `summary.moves` — the tree shows every
  file that was *classified*, only some of which move, so counting the tree
  promised moves the dialog would not make.

**Verification:** 102 tests across four new files —
`test_organization_path_safety.py` (traversal, absolute paths, reserved names,
depth truncation), `test_organization_taxonomy.py` (stem-based merging,
sibling categories staying distinct, confidence coercion, tree building),
`test_organization_hierarchy.py` (nested destinations, the freeze rule,
confidence gating, batched-id mapping, truncation reporting), and
`test_organization_scan.py` (exclusions, depth, symlink loops, unreadable
directories). The 32 pre-existing organization/file-ops tests still pass
unchanged. `pnpm build`, `pnpm lint` (0 errors) and `pnpm test` (23) all pass.

**Known gap:** `_same_category` matches on folder *name*, not identity, so
renaming a folder between runs makes its files look misfiled. Same class of
limitation as the per-page re-index matching by page number.

---

## Desktop window: the true screen corner still offered a resize cursor, not a click, on the maximized close button

**Symptom:** the window looks maximized on launch, but pushing the cursor
into the very top-right corner shows a resize cursor instead of landing a
click on the custom close button underneath it (`TitleBar.tsx`).

**Root cause:** a second layer of the same class of bug an earlier fix
(`4f0b405`, "Fix desktop window not truly maximizing on Windows") already
partially addressed. That fix made `window.maximize()` run through the
real native maximize path in `src-tauri/src/lib.rs`'s `setup()` -- and it
does: the window genuinely reaches OS-maximized state now (confirmed
elsewhere: it covers the taskbar, matches the documented behavior of a
truly-maximized Tauri window). But `decorations:false` removes Windows'
native window chrome entirely, which is what a *normal* window relies on
to automatically suppress edge-resize hit-testing once maximized -- you
can't drag-resize a maximized window in any ordinary app, because Windows
itself stops offering resize cursors at the edges the moment it's
maximized. With decorations off, `resizable:true` is instead implemented
by tao (the windowing layer under Tauri) via its own hit-testing, and that
custom hit-testing doesn't check maximized state before offering a
resize-edge cursor -- so the true screen corner kept reporting "resize
handle" instead of "click me," even though the window really was
maximized underneath. Confirmed via research against Tauri's own issue
tracker (tauri-apps/tauri#8519, #9053, #11788; tauri-apps/tauri
discussion #2064) that `decorations:false` + Windows resize/maximize
interactions are a known, still-open rough edge with no single documented
first-party fix -- this is a workaround, not something Tauri does for you.

**Fix:** `set_resizable(false)` right after `maximize()` in `setup()` --
a maximized window has no legitimate use for edge-resize hit-testing
anyway, so removing it outright removes the phantom region along with it.
Re-enabled via a new `.on_window_event` handler listening for `Resized`
(the same event `TitleBar.tsx` already listens to for its own
maximize/restore icon, since it's what actually fires on every path back
to a normal window -- the restore button, double-clicking the drag
region, or an OS snap shortcut -- rather than needing to track whichever
of Tauri's maximize-specific events exists on a given platform).

**Verification:** `cargo check` clean. Launched `pnpm tauri dev` -- clean
build (16.35s), the window process (`app.exe`) started and stayed up, no
panics in the log. **Not independently verified beyond that**: this is a
native OS mouse-cursor/hit-test behavior on a real desktop window, which
is outside every tool available in this session (the Browser pane drives
a web browser tab only, never a native window) -- confirming the actual
corner-click now works requires a human physically doing it.

---

## Tooltips now open instantly, not after a delay

**Ask:** the info tooltips (Settings' Field, the indexing panel's
NumberField) took about a second to appear on hover -- wanted immediate.

**Fix:** removed the `delayDuration={1000}` override from both `Tooltip`
usages. Neither needed its own value in the first place -- the app-wide
`TooltipProvider` (`app/providers.tsx`) already defaults to `0`ms; the
1000ms (previously 2000ms) was a deliberate override added when these
tooltips were first built, reasoning that a fully-instant hover for
read-on-demand help text might feel more urgent than it should. That
reasoning didn't hold up in practice.

**Verification:** measured in the running app -- hovering Settings'
Temperature label and the indexing panel's Images info icon each opened
their tooltip with the correct text within a single hover action, no
observable delay. `pnpm build`/`lint`/`test` clean (0 errors, 39/39
passing).

---

## Indexing control panel refinement: Extract loses its hint, tooltips anchor to the icon, layout tightened

Follow-up to the previous entry's narrowing/decluttering pass.

- **Extract's hint removed entirely**, not converted to a tooltip like the
  others -- "parses documents" was already implied by the field's own name,
  so it's the one field with no info icon at all now.
- **Images/Embed/Store's inline hints moved to the same tooltip pattern
  Batch size already had.** `NumberField`'s `hint` prop is now all-or-
  nothing: omit it (Extract) for a plain label, or pass it and get the
  icon+tooltip treatment -- the old "inline caption paragraph" mode is gone
  since nothing uses it anymore.
- **The tooltip's own trigger is now the info icon alone, not the whole
  label.** Radix positions a tooltip relative to whatever element is its
  trigger; wrapping the entire label (text + icon) made the tooltip
  visually center on wherever the label's text happened to be widest, not
  on the icon a user actually hovered. Verified in the running app: the
  tooltip's rendered center-x exactly matched the icon's own center-x
  (803px both), not the wider label's. Cost: the icon needs its own
  accessible name now that it's the real interactive element (`aria-label
  ="More info"`, `aria-hidden` removed) -- it was purely decorative before,
  when the label itself carried the accessible name.
- **Label text now starts at the same x the digit inside the input does.**
  `Label` got `pl-2.5`, matching `Input`'s own built-in `px-2.5` -- without
  it, the label word sat flush at the field's left edge while the digit
  inside the input sat ~10px in from the input's own left edge (its own
  padding), two different starting x's stacked on top of each other despite
  looking like they should align. Confirmed via computed styles: both
  paddings are exactly `10px`.
- **The "Pipeline tuning" heading and the fields are now one row, not
  stacked** -- the fields column starts right after the heading via normal
  flex flow (a real neighbour relationship, not a guessed pixel offset) and
  is capped at `max-w-xl` so it reads as one deliberate, compact block
  short of the panel's far right edge instead of a full-width strip with a
  lone field's worth of content and a lot of dead space past it.

**Verification:** measured in the running app (again via a `localStorage`
-injected fake source for visual testing only, removed afterward) --
fields start at x=532, right after "Pipeline tuning" ending at x=508 (a
24px gap, matching `gap-x-6`); Extract has no icon, the other four do;
label/input padding-left both compute to `10px`; hovering Embed's icon
opened a tooltip reading "Usually the bottleneck" centered exactly on the
icon. `pnpm build`/`lint`/`test` clean (0 errors, 39/39 passing).

---

## Library's indexing control panel: dropped redundant text, narrowed the number fields

**Ask:** the tuning panel's persistent caption text ("Applies to the next
indexing run. Affects speed only, never results." / the embedding-model
line) didn't add anything the user considered worth keeping; the number
boxes were far wider than the 1-3 digit values they hold; Batch size's
hint could get the same info-tooltip treatment Settings just got.

**Removed:**
- The idle-state caption ("Applies to the next indexing run...") -- kept
  the *active*-state one instead of dropping both: "Locked while indexing"
  is the real, non-obvious reason every field is disabled right when a
  user might wonder why, which is a different class of information than
  restating the obvious while idle.
- The embedding-model line entirely, not just hidden -- that fact (current
  model, and that changing it invalidates every stored vector) already
  lives in Settings' Embedding card, where the model is actually chosen.
  Repeating it here, as read-only text next to fields that don't control
  it, was the genuinely redundant half of what this panel used to show.

**Narrowed:** every number field's `<Input>` is now `w-20` (80px) instead
of stretching to `w-full` of its grid cell -- these hold at most 3 digits
(`maxEmbedBatchSize` is 512, `maxWorkersPerStage` is 16). The surrounding
layout changed from two stacked `grid grid-cols-2 sm:grid-cols-4` blocks
(one of them holding a single lonely field, Batch size, three-quarters
empty) to one `flex flex-wrap` row where each field sizes to its own
content instead of an evenly-divided column -- narrowing the boxes without
this would have just left dead space *inside* each grid cell rather than
using it. Renamed the section label "Pipeline workers" -> "Pipeline
tuning" since Batch size now sits in the same row and isn't a worker
count.

**Batch size's hint moved to a tooltip:** same component and interaction
as Settings' `Field` (`ModelCombobox`'s sibling pattern, not reused code
since `NumberField` lives in a different file -- info icon hidden until
hover/focus, ~1s delay, no `cursor-help`), added as an opt-in
`hintPlacement="tooltip"` prop on `NumberField` rather than a second
component. The other four fields keep their inline one-line hints
unchanged -- short enough already that converting them wasn't asked for
and wouldn't have removed any real clutter.

**Verification:** measured in the running app (a fake source injected
directly into `localStorage`'s `omnifile-library-sources` key for visual
testing only -- pure frontend state, never touched the backend/database --
removed again afterward). All 5 number inputs render at 80px width,
flowing in one row via `flex-wrap`; neither removed caption appears;
Batch size's label carries the info icon and its tooltip shows "Chunks
per embedding call" on hover. `pnpm build`/`lint`/`test` clean (0 errors,
39/39 passing).

---

## Settings/Library contradicted each other on "is anything indexed" -- a test leak, not a Library bug

**Symptom:** Settings' Embedding card said "Index isn't empty -- 3 file(s)
are currently indexed," while Library showed the empty "No folders in your
library yet" state. The user had genuinely emptied Library.

**Root cause:** not a UI bug at all -- both screens were reporting their
real, correct sources of truth; the *data* was wrong. Querying the
permanent `metadata` table directly (`METADATA_DATABASE_URL` from `.env`,
the same database the live dev backend uses) showed exactly 3 rows, all
with paths like `...\pytest-of-ahmed\pytest-51\test_extraction_failure_is_rec0\bad\broken.pdf`
-- pytest tmp-dir debris, not anything the user indexed.

`tests/integration/test_text_pipeline.py::test_extraction_failure_is_recorded_and_retried`
deliberately feeds a corrupt PDF through the pipeline to assert the
failure path. `discovery_producer.py` writes a permanent identity row
(`metadata_db.upsert_identity`) at **discovery** time, before extraction
even runs -- correct, by-design behavior (it's how stable file-identity/
rename-detection works, see `docs/indexing/pipeline/1.discovery.md`) but
it means a row lands in the permanent `metadata` table regardless of
whether extraction later succeeds. This test's own `finally` block only
called `jobs.delete_by_job_id(job_id)` (the transient jobs buffer) --
never `metadata_db.delete_by_job_id(job_id)`. The file's own
`cleanup_jobs` fixture, used by every *other* test in this module, does
both and its docstring explains why; this one test predated that fixture,
used bespoke cleanup, and never got the second delete. Every run left one
more permanent phantom "indexed" row behind. This session's own `pytest`
runs (twice, for the earlier merge and model-fix work) did exactly that
against the real dev database in `.env` -- not a scratch DB, per
`docs/DEVELOPMENT_WORKFLOW.md`'s guidance, which these runs should have
followed and didn't.

**Fix:** the `finally` block now deletes both rows, matching the
established `cleanup_jobs` convention. Verified the fix holds: ran the
full suite (which exercises this test) and confirmed the `metadata` table
still held exactly the 3 *pre-existing* rows afterward -- no new one
added. Then deleted the 3 leaked rows directly (`DELETE FROM metadata
WHERE job_id = ...`, all three confirmed to be the pytest-tmp paths above,
not real user data) and confirmed no orphaned `chunks`/`vectors` rows
existed for them.

**Verification:** `GET /index/status` and `GET /settings/embedding` both
now report `0`/`indexedFileCount: 0`, matching Library's already-correct
empty state -- the contradiction is gone because the underlying data is
now correct, not because either screen changed how it reads it. Full
`pytest` still 511 passed, 22 skipped (no regression).

**Note for future sessions:** running the full suite against the real
`.env` database (instead of a scratch one) is the actual process gap that
let this happen -- the fix here closes the specific leak in this one
test, not the general risk. `docs/DEVELOPMENT_WORKFLOW.md`'s scratch-DB
guidance should be followed for integration-test runs going forward.

---

## Settings tooltip pass: shorter delay, discoverable-not-decorated icon, tighter copy

Follow-up to the previous entry's hover-tooltip conversion, refining the
interaction and the copy itself.

- **Delay 2000ms -> 1000ms.** Read-on-demand reference text still shouldn't
  compete with a normal 80-160ms hover response, but 2s read as sluggish
  in practice.
- **The info icon is now invisible until the label is hovered or
  focused** (`opacity-0 group-hover:opacity-60 group-focus-within:opacity-60`,
  `duration-fast`/`ease-standard` -- the app's existing hover-transition
  tokens), not a permanently-visible 60%-opacity glyph. The icon was meant
  to be a subtle "there's more here" affordance, not a fourth thing sitting
  in the label row at rest.
- **`cursor-help` removed.** The info icon is already the "more here"
  signal; a question-mark cursor on top of it duplicated the same message
  and was the one part of this pattern that didn't match how the rest of
  the app's plain labels behave.
- **Image Analysis's Model field lost its helper entirely.** "Applies
  immediately, including to a document indexing run already in
  progress..." was judged not worth keeping even behind a hover -- removed,
  not just hidden.
- **Every remaining helper string rewritten shorter**, dropping the
  numeric range from each (already enforced by the input's own `min`/`max`
  and restated in the validation error if it's ever violated, so repeating
  it in the tooltip was redundant) and cutting to one plain sentence:
  - LLM/VLM Provider (Ollama): "Run all LLM calls locally."
  - LLM Provider (Groq): "Sends document text and images to Groq for
    answering, image analysis and Organization."
  - Temperature: "Lower is more focused, higher is more varied."
  - Max answer tokens: "Longest answer the model may produce."
  - Context budget: "Retrieved context sent to the model per answer. Keep
    it below your model's context window."
  - Default results: "Results returned when a search doesn't specify a
    count."
  - Prompt-injection defences (test-mode demo toggle, not normally visible):
    shortened to match the same voice.

**Verification:** measured in the running app -- icon `opacity` is `0` at
rest on every field with a helper (confirmed via a hard reload, since
hash-router navigation to the same route doesn't remount and can leave
stale pre-edit state behind); the compiled CSS rule
`.group-hover\:opacity-60:is(:where(.group):hover *)` is present and the
label carries the `group` class; `cursor` computes to `default` (`help` is
gone). Hovering Temperature and LLM Provider (Ollama) each opened a
tooltip with the exact new copy above. VLM's Model field has no icon and
no `group` class -- helper genuinely removed, not just hidden. `pnpm
build`/`lint`/`test` clean (0 errors, 39/39 passing).

**Environment note, not a product finding:** this sandbox's Browser pane
isn't visually composited, so a real trusted hover's *continuous* CSS
`:hover` state doesn't reliably persist across separate automation calls
here (Radix's own JS pointer-tracking is unaffected and worked correctly
throughout) -- confirmed via the compiled CSS rule and the `group` class
instead of relying solely on a live `:hover` snapshot for that one check.

---

## Settings: even first-row card heights, and guiding text moved into hover tooltips

Two follow-up UX refinements to the two-column Settings grid and the
`Field` form primitive introduced in the prior two entries.

### First-row cards (General, Omni balance) now match height

**Ask:** General and Omni balance sit side by side but General was visibly
shorter, unlike LLM/Image Analysis in the row below (which were already
close to even).

**Fix:** both cards take `self-stretch` -- on *both*, not just General, so
whichever is naturally taller still defines the row instead of hardcoding
"General grows" as a one-way rule that would silently stop working if
Omni balance's own content ever shrank. Scoped to this one pair only: the
grid's `items-start` (`SettingsPage.tsx`'s layout comment) was a deliberate
earlier fix so a short card (Connections) doesn't stretch to match a
genuinely long one next to it (Embedding) -- General/Omni balance is the
one pair close enough in length that equalizing reads as intentional
rather than as dead space.

**Verification:** measured in the running app -- General and Omni balance
both render at 208px; LLM/Image Analysis (277px/275px, already close) and
Embedding/Connections (489px/143px, deliberately uneven) unaffected.

### Field guidance text: persistent paragraph -> hover tooltip on the label

**Symptom/ask:** nearly every field in Settings had a permanent
`text-muted-foreground` paragraph under it explaining what the field does
("AI processing stays on this machine...", "Lower is more focused and
consistent; higher is more varied. Range 0-2.", etc.) -- correct
information, but it made the page read as a wall of text before anyone
had asked a question, working against the "progressive disclosure"
principle (`docs/DESIGN_PRINCIPLES.md`, Structure).

**Fix:** `Field`'s `helper` prop no longer renders inline. A field that
has one gets a small info icon next to its label; hovering (or focusing,
for keyboard users -- Radix's `TooltipTrigger` handles that automatically
via `asChild`) either one for ~2s reveals the same text in a tooltip
(`delayDuration={2000}`, overriding the app-wide `TooltipProvider`'s
`0`ms default -- this is deliberately slower than a normal UI tooltip
since it's read-on-demand reference text, not an urgent affordance hint).
`Field`'s `error` is unaffected and still always visible -- something the
user must act on now is not the same class of information as "here's what
this setting means," and hiding it behind a hover would contradict
`error-clarity`.

One inline paragraph wasn't going through `Field.helper` at all -- Image
Analysis's "Applies immediately, including to a document indexing run
already in progress..." note was a standalone `<p>` below the Model
field's Ollama-picker block. Folded into that field's `helper` for the
same treatment, since it's the same category of guidance text the ask was
about, just structurally inconsistent with the rest of the page.

**Verification:** measured in the running app -- every field without a
`helper` (Theme, Interface scale, API key, Base URL, both Providers,
Embedding's Model, ...) renders with a plain label, no icon, no tooltip
wrapper; every field that had guidance text (LLM Provider, Temperature,
VLM Model, Max answer tokens, Context budget, Default results) renders
with the icon and opens a tooltip carrying the exact original copy on
hover. Confirmed dark mode contrast on the tooltip chip (unmodified
`TooltipContent` -- `bg-foreground`/`text-background`, the existing
recipe, not something newly introduced here). `Field`'s error path
(numeric field validation) still renders directly under the input,
untouched. `pnpm build`/`lint`/`test` clean throughout (0 lint errors, 39
tests passing).

---

## Groq default LLM model retired (404 on llama-3.3-70b-versatile), and a searchable Model field

### Symptom -> root cause -> fix

**Symptom:** Settings' "Test connection" (and every real Ask) failed with
`Error code: 404 - {'error': {'message': 'The model `llama-3.3-70b-
versatile` does not exist or you do not have access to it.', ... 'code':
'model_not_found'}}`.

**Root cause:** Groq retired `llama-3.3-70b-versatile` (and
`llama-3.1-8b-instant`) from its production catalog. `GenerationConfig`'s
default (`omnifile/config/generation.py`), the Settings UI's
`GROQ_MODEL_PRESETS` list, and a persisted Settings row from before the
retirement could all still be pointing at it -- every one of those is now a
guaranteed 404, not just a stale-looking default.

**Fix:** `GenerationConfig.model` now defaults to `openai/gpt-oss-20b` --
Groq's current default-tier open-weight production model.
`GROQ_MODEL_PRESETS` (SettingsPage.tsx) is now
`["openai/gpt-oss-20b", "openai/gpt-oss-120b"]`. `ImageAnalysisConfig`'s VLM
default (`qwen/qwen3.6-27b`) was left alone -- it's a currently-valid Groq
preview model and the user's report was specifically about the LLM/Ask
path, not image analysis. A *persisted* Settings row from before this fix
still needs to be changed by hand once (this only fixes what a fresh
install, or a fresh model pick, gets) -- that's what the new Model field
below is for.

**Verification:** `pytest` (511 passed, 22 skipped, same as before this
change) confirms nothing else asserted the old default except
`tests/unit/test_cloud_settings_routes.py`, updated alongside it. Confirmed
Groq's current catalog and `llama-3.3-70b-versatile`'s absence from it via
Groq's own docs before picking the replacement, rather than guessing from
memory.

### Settings' Model field: native `<input list>` -> a searchable combobox

**Ask:** replace the browser-native `<input list="..."> + <datalist>`
model picker (LLM, VLM, and Embedding's Model fields) with a click-to-open,
type-to-filter dropdown -- and make mistyping something that doesn't exist
harmless instead of silently saving it.

**What shipped:** `features/settings/components/ModelCombobox.tsx`, one
component reused across all three fields. Clicking/focusing opens the full
list; typing filters it by case-insensitive **startsWith** (typing "Llama"
narrows to models whose id starts with it, not ones that merely contain it
-- e.g. it would not match a hypothetical "codellama-something"). Selecting
an option (click or Enter on the keyboard-highlighted one) commits it, the
same as typing the full id exactly and then blurring/tabbing away.

The component has one behavioural fork, `strict`, because the two
providers' catalogs mean genuinely different things:

- **Groq (LLM + VLM Model fields, `strict`)**: the catalog
  (`GROQ_MODEL_PRESETS`/`GROQ_VLM_MODEL_PRESETS`) is closed and short enough
  to list in full. Typing something that isn't in it and clicking away
  reverts the field to whatever was last actually saved and never calls
  `onCommit` -- exactly the brief's "type 'ahmed', nothing changes, and it
  reads back the real model once you click away." This is also what makes
  the class of bug above unrepeatable: a value outside the known-valid list
  can no longer reach the backend as a new setting.
- **Ollama (all three fields when that provider is selected, non-strict)**:
  deliberately left open. `OllamaModelPicker`/`MachineRecommendations`'
  existing "type a model that isn't installed yet, then Download it" flow
  depends on the field accepting free text -- Ollama has no fixed catalog
  the way Groq does (already true before this change; see
  `ollama-installed-models`'s old docstring). Making this field strict too
  would have silently broken that flow, so unmatched typed text commits as
  typed instead of reverting.

Embedding's Model field reuses the same component for the Ollama provider
case (same non-strict behaviour, same installed-models list) but keeps
`strict={false}` unconditionally -- there's no Groq-style closed catalog
for "local" (sentence-transformers) embeddings either, so `options=[]` and
it behaves like a plain text field, matching what it did before.

**Verification:** `src/features/settings/components/ModelCombobox.test.tsx`
(new, 8 tests) exercises open-on-focus, startsWith filtering
(case-insensitive, prefix not substring), click-to-select, the strict
revert-with-no-commit path, strict commit-on-exact-typed-match, non-strict
commit-on-unmatched-free-text, Escape-reverts-without-blurring, and
Enter-selects-the-highlighted-option. `pnpm build`/`pnpm lint`/`pnpm test`
all clean (0 lint errors, 5 pre-existing accepted warnings unchanged, 39/39
tests passing including the new file).

**Not verified in-app:** no backend was running for this pass (Docker
Desktop was stopped), and these three fields only render once
`!backendDown && settingsAvailable`, so the combobox wasn't exercised
against a live GET /settings response or a live save round-trip -- only
against the unit tests' harness, which reproduces the same
`key={value}`-remount-on-commit contract the real call sites use.

---

## Library's phantom scrollbar, and a two-column Settings layout

Two UI asks, unrelated except that both are layout.

### Library: a scrollbar that appeared and vanished on a 14-second loop

**Symptom:** on Library, the window's vertical scrollbar flickered in and out
with no content to scroll to. Nothing the user did triggered it; it came and
went on its own.

**Root cause:** `LibrarianDecoration`'s image is `absolute bottom-0`, which
takes it out of normal flow — but an absolutely-positioned box still
contributes to its scroll container's **scrollable overflow** area, and CSS
transforms count toward that area too. Its idle wobble animates
`y: [0, -5, 4, -3, 5, 0]` with `rotate: [0, -3, 2, -2, 3, 0]`; anchored flush
at the page bottom, the positive-`y` keyframes plus the rotation swinging the
lower corners down pushed it past the page box on every loop. That overflow
propagated up to `AppShell`'s `overflow-y-auto` div, which is the window's
scroll container. At rest the overflow was exactly 0 — which is why the
scrollbar flickered rather than simply being present.

**Fix:** wrap the decoration in a `pointer-events-none absolute inset-0
overflow-hidden` clip layer. The wrapper is exactly the page box, so it
contributes no overflow of its own, and it clips the wobble instead of
letting it extend the page. Fixed in `LibrarianDecoration` itself, so both
call sites (desktop and cloud Library) get it. The alternative — putting
`overflow-hidden` on the page root — was rejected: that root also contains
real content and would risk clipping dropdowns and tooltips.

**Verification:** measured `scrollHeight - clientHeight` on the scroll
container in the running app while applying the animation's most extreme
downward keyframe (`translateY(5px) rotate(3deg)`) by hand — the preview
tab reports `document.hidden`, so `motion`'s rAF loop never ticks and the
wobble had to be reproduced deterministically rather than waited for. Old
markup: **9px** of overflow at that keyframe, 0 at rest. With the clip
wrapper: **0 in both**. The image itself still renders unchanged (160×320,
opacity 0.7, flush to the bottom edge).

### Settings: cards paired two-per-row, and two renamed

**Ask:** the single `max-w-lg` column left most of a wide window empty.

**Change:** the card stack became a two-column grid above `xl` —
General/Omni balance, LLM/Image analysis, Embedding/Connections, with
Advanced spanning both columns beneath them. The pairs are **DOM order** fed
to `grid-cols-2`, not placement classes, so a card that drops out (cloud
mode hides Embedding; a down backend hides four of them) reflows instead of
leaving a hole. `items-start` keeps a short card at its natural height rather
than stretching it to match a tall neighbour. Below `xl` the container caps
at `max-w-lg` and falls back to the original single column — carrying
`max-w-6xl` down into the one-column case would have stretched a single card
to ~1000px and stranded every field's control far from its label.

Two sections were renamed for what they are rather than how they're built:
**AI → LLM** (Image Analysis and Embedding are equally "AI", so the old title
named the category, not the card's subject) and **Cloud / Connections →
Connections (More data sources)**. The backend-unavailable copy that referred
to "Cloud/Connections above" was updated to match.

**Verification:** measured in the running app at 1600px — grid resolves to
`564px 564px` inside a 1152px container, `align-items: flex-start`, error
state spanning both columns; at 1150px it resolves to a single `512px`
column, identical to the previous layout. `pnpm build`, `pnpm lint`
(0 errors), `pnpm test` (31 passing) all clean.

**Not verified in-app:** the four backend-gated cards (LLM, Image Analysis,
Embedding, Advanced) were checked structurally but not rendered, since no
backend was running for this pass.

---

## VLM/embedding settings now reach the running indexing engine

**Symptom:** changing the VLM model in Settings appeared to save (`GET
/settings` reflected it, and it persisted across restarts), but the next
image indexed — in an already-running or freshly-started job, same process —
was still analyzed by the *previous* model. Confirmed live: setting the VLM
model to a deliberately nonexistent name, then indexing a real test image,
still produced a correct caption instead of the expected "model not found"
error, proving the new setting was never actually used.

**Root cause:** `apps/api/main.py`'s `lifespan()` builds `app.state.
indexing_engine` exactly once at process startup, passing the `image_config`/
`embedder` current at that moment into `build_text_indexing_engine()`. That
factory constructs one shared `ImageWorker`/`EmbeddingWorker` per stage and
wires each with a *fixed* `vision_client`/`embedder` reference at
construction time. `POST /settings` was updating `app.state.image_config`
(and, on `/settings/embedding`, `app.state.embedder`) but had no way to
reach into the already-built `ImageWorker`/`EmbeddingWorker` sitting inside
`app.state.indexing_engine` — the two were maintained as separate,
disconnected copies of "the current VLM config" after the engine's
construction. (This was previously documented as deliberate, not a bug — it
wasn't correct: nothing about swapping the reference is unsafe, it just
hadn't been wired up.)

**Fix:** gave the indexing engine a live-swap seam, mirroring the existing
`_rebuild_answer_service` pattern (a plain attribute reassignment is
effectively atomic under the GIL — a thread mid-`run_once()` already holds
whatever reference it read, so no lock or pause is needed):
- `ImageWorker.set_vision_client()` / `EmbeddingWorker.set_embedder()` — swap
  the one collaborator each worker holds.
- `WorkerOrchestrator.find_stage(worker_type)` — locates the single shared
  worker instance of a given stage (all of that stage's threads poll the
  same instance) without tearing down and rebuilding the whole orchestrator.
- `TextIndexingEngine.update_vision_client()` / `.update_embedder()` —
  delegate through the orchestrator; added to the `ITextIndexingEngine` port
  as non-abstract no-op defaults (same pattern as `pause`/`resume`), so an
  engine implementation that cannot live-swap stays a valid port
  implementation.
- `apps/api/routes/settings.py`'s `update_settings` calls
  `update_vision_client` after a VLM change; `update_embedding_settings`
  calls `update_embedder` after rebuilding the embedder — safe there
  specifically because that route's existing empty-index guard (409
  otherwise) already guarantees no in-flight job or existing vector could
  mismatch the new model's dimension.
- Fixed two comments (`main.py`, `settings.py`) that documented the old
  "takes effect on next start" behavior as intentional, and the frontend
  copy under the VLM Model field that said the same thing
  (`SettingsPage.tsx`).
- **Also:** the LLM/VLM/Embedding Model fields now suggest every model
  Ollama actually has installed (a shared `<datalist id="ollama-installed-
  models">`, populated from the same `listOllamaModels()` query
  `OllamaModelPicker` already fetches — one cached result, several readers)
  instead of only validating whatever was typed against that list after the
  fact. Groq's fields keep their own separate hardcoded-preset datalist
  (Ollama has no fixed model catalog the way Groq does, so a real installed-
  models list is the closer equivalent).

**Verification:** unit tests for the touched modules pass; live-repeated the
original reproduction (deliberately-wrong VLM model name, then index a real
image) — now fails immediately with a real "model not found" error from
Ollama instead of silently succeeding against the stale model, then repeated
again with the correct model to confirm the same live-swap path succeeds
too. `apps/api_cloud` was not touched: its settings route doesn't expose VLM
changes at all yet, so this bug isn't reachable there today; the port-level
fix is available to it automatically if that ever changes. Frontend: `tsc`,
`lint`, `pnpm test`, and a live browser check against the real backend
confirmed the Ollama datalist renders all 5 real installed models and is
wired to the LLM/VLM Model fields (Embedding's field couldn't be exercised
live without wiping a non-empty index, but the same ternary was verified
resolves `undefined`/no-list correctly for the non-Ollama provider).

---

## Ollama as a fully offline, user-selectable local runtime (LLM + VLM + embedding)

Asked for: OmniFile working entirely offline through Ollama, with separate
user-selectable models per role (LLM/VLM/embedding), missing-model detection
with a download affordance, and machine-based model recommendations — without
touching the indexing pipeline.

- **What was already there.** `GenerationConfig.for_ollama()` and
  `ImageAnalysisConfig.for_ollama()` already existed (Ollama speaks the same
  OpenAI-compatible chat/vision API Groq does). Embeddings were the one gap:
  `LocalEmbeddingService` (sentence-transformers, in-process) had no Ollama
  equivalent, and Settings never persisted anything — `GenerationConfig`/
  `ImageAnalysisConfig` were rebuilt from hardcoded defaults on every process
  start, so a provider choice reverted on restart.
- **New: `OllamaEmbeddingService`.** Implements the existing `EmbeddingService`
  port (`embed(chunks, job_id) -> list[EmbeddingResult]`) against Ollama's
  native `/api/embed` — added *alongside* `LocalEmbeddingService`, not as a
  replacement; `local` stays the default. Selected via `EmbeddingConfig`
  (new, `omnifile/config/embedding.py`) and `build_embedder()` (new factory).
  Nothing in `modules/text_indexing`, `extractor`, `chunker`, `discoverer`,
  or `retrieval` changed — this is purely a new adapter behind an existing
  port, wired in at `apps/api/main.py`'s composition root.
- **Self-discovered gap while wiring this in**: `apps/api/main.py` was
  calling `build_text_indexing_engine()` without passing the embedder or
  image_config it had just built — the engine's own factory would silently
  construct a *second*, hardcoded `LocalEmbeddingService`/`ImageAnalysisConfig()`
  internally, so a real indexing job would have ignored the user's Ollama
  choice entirely even after all the settings/UI work below. Fixed by passing
  both explicitly.
- **New: settings persistence (`app_settings` Postgres table).** Before this,
  every Settings change was `app.state`-only and reset on restart. A single
  `app_settings` row (id=1, `CHECK (id = 1)`) now stores LLM/VLM/embedding
  provider+model and `default_top_k`; `apps/api/main.py`'s lifespan loads it
  at startup instead of always building fresh dataclass defaults.
- **VLM now exposed in `/settings` for the first time** (previously scoped
  to LLM + `RetrievalConfig.default_top_k` only). A VLM change updates
  `app.state.image_config` and persists. *(At the time of this entry it did
  not reach the already-running `TextIndexingEngine` until the backend's
  next start — see "VLM/embedding settings now reach the running indexing
  engine" above, which fixed that.)*
- **Embedding gets a separate, stricter contract** (`/settings/embedding`,
  not folded into the shared `SettingsIn`/`SettingsOut`): changing the
  embedding model invalidates every existing vector (pgvector's column width
  is fixed at creation time), so the route refuses the change with a 409
  unless `metadata_db.count_files() == 0` — a live switch against a non-empty
  index would otherwise silently produce dimension-mismatched search results.
  No auto-reindex-and-migrate; that's an explicit user action (remove
  folders, change setting, re-add and re-index), not something done for them.
- **New: `modules/model_management`** — `OllamaModelClient` (Ollama's own
  `/api/tags`/`/api/pull`, not its OpenAI-compatible surface) for listing and
  pulling models, plus `machine_spec.detect()` (psutil, cross-platform
  RAM/CPU/arch) and a static `recommend()` catalog. Pull progress is tracked
  in-process (`app.state.model_pull_status`, a background thread updates it),
  polled by the frontend every 1.5s — same pattern `/index/status` already
  uses for a multi-minute background operation, not a new streaming
  mechanism. Like that other in-process status, a backend restart loses
  in-flight pull progress; the frontend's next poll gets a 404 and correctly
  re-shows the "not installed" affordance.
- **Frontend**: Settings gained an "Image Analysis (VLM)" card and an
  "Embedding" card (explicit Save, disabled + warning banner when the index
  isn't empty) alongside the existing "AI" (LLM) card. Each Ollama model
  field gets an `OllamaModelPicker` (installed/not-installed detection,
  download button, live progress bar) and a collapsible `MachineRecommendations`
  panel scoped to that role.
- **Verification.** New hermetic unit tests
  (`test_ollama_embedding.py`, `test_ollama_model_client.py` — both against
  `httpx.MockTransport`, no real network; `test_machine_spec.py` — monkeypatched
  psutil/platform; `test_settings_persistence.py` — real Postgres, skipped
  without `METADATA_DATABASE_URL`) plus a real, no-mocks integration test
  (`tests/integration/test_offline_ollama.py`) that blocks every non-local
  socket connect at the OS layer (`conftest.py`'s `block_non_local_network`)
  and runs a genuine embed round-trip against a real local Ollama server —
  skipped with a clear reason if no reachable model can currently serve
  embeddings, same posture as this repo's existing DB-skip convention.
  Manually verified end-to-end against a real local Ollama install: provider
  switch, live "not installed" detection, recommendations, and settings
  surviving an actual process restart (killed and relaunched the backend;
  `provider=ollama` persisted). `docs/DOCKER.md` gained the manual
  disconnect-networking runbook — the one step that actually proves "fully
  offline" the way a user experiences it, which no in-process test can.
## Library folder cards showed a cumulative document count

**Symptom.** Each folder card showed a running total instead of its own count:
folders holding 6, 3 and 12 documents rendered 6, 9, 21. Reproduced live — with
18 files indexed across nine folders, every card read 18.

**Root cause.** `use-library.ts` set `documentCount` from
`GET /index/status`'s `counts.done`. That field is wrong twice over: it is a
single *global* tally, so it can never answer a per-folder question, and it
reads the *transient jobs buffer*, which housekeeping prunes — so a fully
indexed folder eventually reports zero. The count was also only written when a
run finished, so it never self-corrected on restart.

**Fix.** Counted at the source of truth instead: the permanent `metadata`
table, scoped by path prefix.

- `MetadataDB.count_by_path_prefixes()` — a *concrete* port method defined in
  terms of the existing `list_job_ids_by_path_prefix`, so no implementation
  breaks; `PostgresMetadataDB` overrides it with one batched query.
- `POST /index/document-counts` — its own endpoint, not a field on
  `/index/status`, which is polled every couple of seconds against a
  10-connection pool. POST because the body carries absolute filesystem paths,
  which do not belong in a query string, logs or browser history.
- Prefixes are normalized through discovery's own `normalize_path` (so a
  case-different folder still matches on Windows/macOS) and given a trailing
  separator (so `…/Reports` does not absorb `…/Reports-2024`).
- The UI refreshes counts on mount and after a run, sync or removal — which is
  what makes them survive a restart rather than replaying a stale store value.

**A bug the unit tests missed.** Live verification returned 12 for a
6-document folder: two paths that normalize to the same prefix produced
duplicate `unnest` rows, the join matched each file once per duplicate, and
`GROUP BY` collapsed them into one doubled count. Fixed with `SELECT DISTINCT`
and pinned by a regression test.

**Verification.** `tests/unit/test_library_document_counts.py` (9 tests:
scoping, independence, removal, sibling-prefix isolation, failed files, empty
folders, duplicate prefixes). End to end against the real backend and database:
the endpoint returned 6 / 3 / 2 / 2 / 1 / 0 where `counts.done` was 18, and the
Library screen — seeded with the buggy 18/18/18 — corrected to 6 / 3 / 1 on
mount.

---

## UI redesign: filterable Search, evidence-first Ask, calmer indexing status

Asked for: adopt a reference video's design philosophy (answer-first with
collapsed evidence sources, suggested-query chips, calm motion) without
copying its branding, scoped to what OmniFile's UI already does well per
`apps/ui/docs/DESIGN_PRINCIPLES.md` — a refinement pass on specific screens,
not a rewrite.

- **Search gained an All/Documents/Images filter.** The distinguishing field
  (`source_kind`/`image_index`: whether a chunk is a document's own text or
  VLM-derived text from an embedded image) already existed on every
  `SearchResult` and at rest in the chunk store — it was just never threaded
  through the query path or exposed on the wire. Added `Query.source_type`,
  filtered post-fusion in `HybridSearchService.search` (post-resolve, not a
  retriever-level pre-filter — `IRetriever.retrieve()` has no filter
  parameter, and `source_kind` isn't known until the chunk is resolved; the
  already-over-fetched `candidate_k` pool is resolved in full when a filter
  is active, one batched `chunk_store` call, not per-candidate), and
  re-ranked the filtered results contiguously from 1 so `rank` never reads
  "#2, #5, #9" after filtering. `sourceType` mirrored on both desktop and
  cloud's `/search` routes (structurally identical endpoints, same wire
  shape from `api_shared/wire.py`).
- **Ask's sources are now a collapsed "Evidence-based sources (N)"
  disclosure** (was an always-visible list) with a relevance badge per
  source. The badge is **relative to that answer's own top citation, not a
  literal reading of `score`** — with the default hybrid strategy, `score`
  is an RRF fusion score (`weight/(k+rank)`, k=60), so the single best
  result scores ~0.016. Showing that as "2% match" would read as "barely
  relevant" for the strongest citation. Normalizing against the citation
  list's own max gives an honest relative signal instead of a misleading
  absolute one.
- **New `Disclosure` primitive** (`components/ui/disclosure.tsx`, built on
  Radix Collapsible) replaced three independent hand-rolled copies of the
  same `useState` + `ChevronDownIcon` pattern (Settings' "Advanced" section,
  Library's indexing "Settings" panel, and Ask's new evidence disclosure).
- **Library's indexing status card simplified** to status / files remaining
  / current file / a progress bar, with detailed per-worker counts moved
  behind the migrated `Disclosure` — all backed by data already exposed by
  `getIndexStatus`; ETA was **deliberately left out**, since no backend
  timing/throughput data exists to back an estimate.
- **New optional "Editorial headings" setting** (Settings, local-only via
  `useUIStore`'s persist middleware, not backend-persisted — a pure
  client-rendering preference with nothing for a server round-trip to do)
  applies a serif face to genuinely major headings app-wide via an explicit
  `data-heading="display"` opt-in attribute, **not** a blanket `h1`/`h2` CSS
  selector — several existing `h1`/`h2` elements are small, uppercase,
  tracked-out section labels, and a blanket selector would have wrongly
  restyled them.
- **Home gained suggested-query chips and Search gained a recent-searches
  list** (new persisted `recent-searches-store.ts`, capped at 8, deliberately
  its own store rather than folded into the explicitly in-memory-only
  `useSearchSessionStore`). Both scoped strictly to Documents + Images — the
  backend doesn't index video/audio/code yet, so no example query or filter
  option implies a capability that doesn't exist.
- **Fixed two pre-existing bugs found while implementing the above:**
  `apiClient.search`'s mock-client wrapper silently dropped its `opts`
  parameter (only ever forwarded `query`), which would have made the new
  Search filter a no-op end to end; and the two-line `completedFrom`/
  `totalFrom` progress helpers were private to `use-library.ts` despite a
  second caller now needing them — extracted to
  `features/library/lib/progress.ts` and both call sites updated.
- **Verified:** `pnpm build`, `pnpm lint` (no new problems — the sole error
  and four warnings are all pre-existing, in files this change never
  touched), `pnpm test` 21/21, `tsc -b --noEmit` clean. Backend:
  `pytest tests/unit` 229/229, `pytest tests/integration` 4/4.

---

## Indexing can be paused, resumed and tuned from the Library

Asked for: pause/resume that "integrates cleanly with a future job
scheduling/queue system", plus the worker configuration surfaced in the UI.

- **Built as admission control, not a stop switch.** The engine had no held
  state — jobs move `queued → active → terminal` via atomic claiming — so the
  question was where the decision belongs. It is now a single `AdmissionGate`
  (`text_indexing/application/admission.py`) asked *before* every claim, by the
  worker loop and the discovery producer alike. That is deliberately the seam a
  real scheduler takes over: priorities, per-source ordering, concurrency caps
  and time windows all replace the body of one method, while the orchestrator
  and stage workers never change, because they already ask rather than assume.
  A boolean on the engine would have left every caller reading engine state
  directly — the coupling that makes scheduling a rewrite later.
- **Drain-safe by construction.** Because the gate is consulted before claiming
  and never during, a `run_once()` already underway always completes. Pausing
  therefore cannot abandon a job mid-stage, tear a write, or strand a row in a
  `*-ing` state needing recovery — which is what makes it safe to expose as a
  button at all. Threads stay alive and no job state changes, so resume is
  instant. Discovery honours the same gate, so a paused run stops enqueuing
  instead of racing ahead with work nothing may claim; both loops use a
  *bounded* wait so a stop issued while paused still lands promptly.
  `tests/unit/test_admission.py` pins all of this, including stop-while-paused.
- **Configuration is honest about when it applies.** Thread counts are fixed
  when the orchestrator spins up its threads, so `PUT /index/config` returns
  `409` during an active run and the panel disables the fields rather than
  accepting a change that would silently do nothing. Bounds are served
  alongside the values so the UI cannot drift from what the backend enforces;
  the embedding model is shown but not settable (FR-13.8).
- **Fixed an N+1 introduced by the previous entry's `partialFiles`.** Root
  cause: it looked up the job row and image count *per affected job*, on
  `/index/status` — an endpoint two hooks poll every couple of seconds, against
  a shared pool of 10 connections. Under normal polling the pool was exhausted
  and the backend returned 500s with `psycopg_pool.PoolTimeout`, then failed to
  start at all. Replaced with two aggregate queries (`IJobQueue.get_many`,
  `IImageJobQueue.counts_by_job`, both single-statement overrides of concrete
  port defaults), and `_current_work` now derives its stage from counts already
  fetched — so the endpoint issues a fixed handful of queries regardless of how
  many documents have failed images.
- **Verified:** `pnpm build`, `pnpm lint` (no new problems — the single error is
  the pre-existing one in `document-preview-dialog.tsx`), `pnpm test` 21/21, and
  `tests/unit/test_admission.py` 5/5. **Not yet verified live:** the local
  PostgreSQL service was stopped partway through, so pause/resume was exercised
  against the API once (pause held `analyzing_images` flat for 12s) but the
  resume half and the config endpoints have not been driven end-to-end.

---

## Search/Ask/Library claimed an empty index while search returned results

A UI/UX review of the desktop app. One finding was a real correctness bug; the
rest are clarity and feedback fixes in the same pass.

- **"No documents indexed yet" was answering the wrong question.** Root cause:
  `useHasIndexedContent` returned `sources.length > 0`, and `sources` is
  populated *only* by this client's own "Add folder" button (Source is a
  frontend-only concept — see `library-store.ts`). So it reported "did I
  personally click Add folder", not "is anything indexed". Anyone who indexed
  with the CLI worker — the route `README.md` documents for browser mode,
  which has no folder picker — restored a database, or switched machines was
  told their populated index was empty. Confirmed live: `GET /search?q=time
  series` returned ranked results with page numbers while the Search page
  showed the empty state.
- **The obvious fix would not have worked.** `GET /index/status`'s `counts`
  reads the *transient* jobs buffer, which housekeeping prunes after the
  retention window, so a fully-indexed corpus reports `counts={}` forever.
  Only the permanent store can answer this, so `MetadataDB.count_files()` was
  added (concrete default returning 0, like `update_path`, so test fakes need
  not implement it) and surfaced as `indexedFiles`. The hook now ORs that with
  the local list, so a folder mid-first-run — enqueued, nothing committed yet
  — still doesn't flash the empty state. Regression test added for the exact
  case: backend has files, local list empty.
- **Indexing progress named nothing.** The poll loop only wrote to the store
  on *completion*, so a long run showed an indeterminate spinner for its whole
  duration. `currentFile` and `currentStage` were added to the status payload
  (stages checked furthest-along first, so the reported stage is the real
  one), and the loop now publishes every tick. ETA is computed from observed
  throughput but withheld until discovery has finished *and* 3 files have
  completed — with one or two samples it swings between "2 minutes" and "40
  minutes", which is worse than no estimate. Verified live: "Analyzing images
  · 6 of 7 files · The Explanatory Gap.pptx".
- **A document that lost images looked identical to a complete one.** The
  fan-in barrier releases a parent once every image reaches a terminal state,
  *including permanently failed* (FR-7.7) — so the document is `done` and
  nothing said otherwise. `partialFiles` now reports them, grouped by parent
  job, via `IImageJobQueue.list_by_status` (promoted to the port; the concrete
  queue already had it). Found real damage on the sample corpus: 211/217,
  105/136, 1/4 and 3/30 images indexed, all four previously shown as clean
  successes, all lost to Groq rate limits. Raw provider JSON (org ids, billing
  links) is mapped to an actionable line, with the original kept in `title`.
- **Settings accepted values it should not have.** Max answer tokens and
  Context budget had no visible bound and no client-side check — a context
  budget above the model's window breaks every later Ask. Bounds now live in
  one `NUMERIC_BOUNDS` map feeding the input's `min`/`max`, the helper text
  and the validation message, and blur validates before saving. Verified:
  `999999999` showed "Must be between 256–128,000" and the backend still held
  `6000`. The save confirmation is now a "Saved" label rather than a 3.5px
  checkmark, since saving happens on blur — the moment attention moves away.
- **Two discoverability fixes.** The nav rail's "Help & Support" row had no
  destination and its dimmed styling read as "disabled right now" rather than
  "does not exist"; removed until there is something to point at. The
  Retrieval Evaluation page's pipeline worker counts moved behind an Advanced
  disclosure — they change indexing speed, never a score — leaving only the
  controls that affect the result visible by default.
- **Verified:** `pnpm build`, `pnpm lint` (clean for every touched file),
  `pnpm test` 21/21, and each item exercised in the running app against a live
  backend. `pytest` was 224 passed / 4 failed in `tests/integration/`; the
  module diff is 32 added lines forming three new methods with nothing
  existing modified, and those tests assert against global job state
  (`list_by_status(DONE) == []`) — the known non-isolation issue — but the
  baseline comparison was **not** completed, so treat their pre-existing
  status as unconfirmed.

Two things found and deliberately **not** fixed here: completion still
requires `discoveryDone`, an in-process engine flag, so a UI attached to a run
started elsewhere (or after a backend restart mid-run) shows "indexing"
forever; and pause/resume was scoped out, since the engine has no held state
and it belongs with a real job-scheduling design.
## Per-page incremental re-indexing (skip unchanged pages/images on re-index)

Asked directly, again: "if a 200-page document has one page edited, does the
whole thing re-index?" The honest answer at the time was yes — change
detection was file-level only, and `chunk_index`/`image_index` were global
running counters, not page-anchored, so true per-page skipping was unsafe
without more work. This closes that gap.

- **Root cause / prior limitation.** Per-page content hashes were already
  collected into the `pages` table (see "File identity is now stable..."
  below) but nothing consumed them — every re-index cleared and re-chunked
  the whole document and re-sent every image to the VLM, regardless of how
  many pages actually changed.
- **Fix.** `ExtractionWorker.run_once` now compares each page's freshly
  chunked content hash against the stored one (`MetadataDB.get_page_hashes`)
  and skips re-chunking/re-embedding/re-analyzing any page whose hash is
  unchanged, clearing and re-processing only pages that changed, disappeared
  (stale-page cleanup via `MetadataDB.delete_page_hashes`), or are new.
  `ImageWorker._process_standalone` gets the equivalent whole-job clear for
  standalone image files (no page concept, and always `image_index = 0`).
- **Numbering scheme.** `chunk_index`/`image_index` are **never** reused or
  predicted from a page number — that would require a migration and risks
  collisions with existing rows on unchanged pages. Instead, both continue
  upward from the current max (`ChunkStore.get_max_chunk_index`,
  `IImageJobQueue.get_max_image_index`), so numbers stay unique per job
  without needing to be page-predictable.
- **Self-discovered collision (image_index).** `Extractor.extract_images()`
  recounts image indices from scratch every call, for within-call xref
  dedup only. With page-scoped clearing, an untouched page's OLD
  `extracted_images` rows survive; without renumbering, a fresh recount on a
  later run could reassign an already-in-use index to an unrelated NEW
  image, colliding on `image_id` — `ExtractedImagesQueue.save` is
  `ON CONFLICT DO NOTHING`, so the new image would be silently dropped and
  never analyzed. Fixed by renumbering via `get_max_image_index` in
  `_enqueue_images`, mirroring the chunk_index fix above.
- **Self-discovered gap (non-paginated formats).** DOCX/TXT/CSV/MD
  extraction always reports `page_number = None` (no page concept), so the
  original per-page-only clearing logic silently reintroduced the exact
  stale-trailing-chunks bug already fixed once for the whole-job case (a
  shrunk file left old chunks past the new content's end). Fixed with an
  explicit whole-job clear path (`_clear_whole_job`) that runs once per
  re-index for any format with no page numbers.
- **Known limitation, stated plainly.** Page matching is by page **number**,
  not a stable page identity — inserting or deleting a page shifts every
  later page's number, so an edit that changes page count still causes every
  page after the insertion/deletion point to be treated as "changed" (safe,
  just not optimal). Skipping is exact only for same-page-count edits.
- **Verification.** New integration tests in `test_stable_identity.py`
  (`test_multipage_edit_only_reprocesses_the_changed_page`,
  `test_multipage_first_index_processes_every_page`,
  `test_deleted_page_cleans_up_its_chunks_and_images`) assert, via a
  recording fake vision client, that only the changed page's image is
  re-sent to the VLM and unchanged pages' chunk/vector rows are untouched.
  Full suite (`tests/unit` + `tests/integration`): 238 passed, 19
  pre-existing skips, 0 failed.

---

## Re-indexing a document lost its already-analyzed images

Asked directly: "if a 200-image document has its text edited, does the whole
thing re-index?" Tracing the actual re-index path to answer honestly turned
up a real bug, not a performance question.

- **Root cause.** `_reindex_existing` cleared chunks/vectors for the job_id
  before re-enqueuing, but never touched the `extracted_images` table.
  Those rows are keyed by `(job_id, image_index)` — stable across a
  re-index, since image ordering doesn't usually change — and
  `ExtractedImagesQueue.save` is `INSERT ... ON CONFLICT DO NOTHING`. So for
  any image whose index matched a row already sitting there from the
  *previous* version, the re-insert silently did nothing: the row kept its
  old terminal status, `ImageWorker` (which only ever claims
  `queued_analyze_image` rows) never touched it again, and the image was
  never re-sent to the VLM — while its caption/OCR-derived chunks had just
  been deleted by the clear step above and nothing regenerated them. A text
  edit could silently drop a document's image-derived search content
  entirely, not just skip re-processing it.
- **Fix.** `_reindex_existing` now also clears `extracted_images` for the
  job_id before re-enqueuing, exactly like it already does for
  chunks/vectors. `DiscoveryProducer` gained an `extracted_images`
  dependency (optional, same pattern as `chunks_buffer`/`vector_buffer`),
  wired through `factory.py` from the `ExtractedImagesQueue` instance it
  already constructs.
- **Scope, stated plainly:** this makes re-indexing *correct* — every image
  in the new version gets freshly analyzed — not incremental. A 200-image
  document with one sentence of text changed still re-sends all 200 images
  to the VLM; nothing here skips images whose content didn't change. That's
  the same class of future work as the deferred per-page PDF skipping
  (`docs/CHANGELOG.md`, "File identity is now stable...") — not attempted
  here, for the same reason: it needs a way to tell an unchanged image apart
  from a changed one at the same index, which doesn't exist yet.
- **Verified two ways.** First, confirmed the bug directly: with the fix
  temporarily disabled, a document edited and re-indexed showed
  `vision_client.calls == 0` on the second pass — the image was never
  re-sent. Restored, the same test shows `calls == 1` and the chunk store
  holds the new caption, not the old one. Captured as
  `test_content_edit_reanalyzes_existing_images_not_just_text` in
  `tests/integration/test_stable_identity.py`, using two `_TaggedVision`
  instances with distinguishable output so the test can tell "reused stale
  caption" apart from "genuinely re-analyzed." Full suite: 235 passed, 19
  skipped.

---

## First-ever folder scan buffered every file instead of streaming them

Found by walking through the stable-identity design scenario by scenario: a
first-time scan of a large folder would enqueue nothing to the workers until
the *entire* folder had been walked, defeating the pipeline's own streaming
design for exactly the case where it matters most.

- **Root cause.** Any file with no path match was unconditionally held in
  memory until the whole walk finished, so `_reconcile_new_and_renamed`
  could tell a rename apart from an unrelated new file. On a first scan of a
  folder that's *every* file — nothing is indexed there yet, so every file
  has no path match — meaning the entire folder sat buffered, and workers
  stayed idle for the full walk before a sudden batch landed all at once.
  The check needed to tell "new" from "renamed" apart (something matching
  by content hash) can only ever succeed if something is already indexed
  under the scanned root at all — a fact knowable once, up front, not
  worth re-deriving per file.
- **Fix.** `DiscoveryProducer.seed` now checks once, before the walk, whether
  anything is indexed under the scanned root
  (`MetadataDB.list_job_ids_by_path_prefix`). If nothing is, a rename is
  structurally impossible for the whole scan, and new files are enqueued
  immediately as discovered — identical to how the "changed" branch already
  streamed. The buffer-until-the-walk-finishes path is unchanged and still
  runs exactly as before whenever a rescan actually has something to check
  new files against.
- **Verified:** `tests/unit/test_discovery_producer.py` (new, in-memory
  fakes, no database) proves the streaming behaviour directly — a recording
  fake discoverer confirms each file already has a job row before the next
  one is even requested from the generator (`[0, 1, 2, 3]`, not `[0, 0, 0,
  0]`) — and confirms the rescan/rename path still buffers correctly and is
  unaffected. Full suite: 234 passed, 19 skipped.

---

## Pre-existing rows weren't recognized on the first post-upgrade scan

Found while walking through the stable-identity change scenario by scenario:
a database populated by the *old* content-derived `job_id` scheme wasn't
actually covered by any of that change's tests — every integration test
started from an empty database.

- **Root cause.** `MetadataDB.get_by_path` matches on the new
  `path_normalized` column, which is `NULL` for every row written before
  this migration. SQL's `NULL = 'x'` is never true, so the lookup silently
  returns nothing for a pre-existing file. Discovery would then treat it as
  brand new — mint a fresh `uuid4`, fully re-index it — while the old row
  sat there orphaned forever with no identity columns populated. Exactly the
  duplicate-index bug the whole feature exists to eliminate, just moved to
  trigger once at upgrade time for every already-indexed file instead of on
  every edit.
- **Fix.** `PostgresMetadataDB._ensure_schema` now backfills
  `path_normalized` for any row missing it, in the same migration step that
  adds the column — one `UPDATE ... WHERE path_normalized IS NULL`,
  replicating `normalize_path`'s rule (lower-case, trailing dots/spaces
  stripped) in SQL. `content_hash` is deliberately **not** backfilled (would
  need to re-read every file from disk); its absence costs at most one
  avoidable re-index per file if that file's stat happens to differ before
  its `content_hash` is first populated — real but bounded work, never a
  duplicate row.
- **Verified:** a script simulating a pre-migration database (hand-inserted
  row, no identity columns, then constructing `PostgresMetadataDB` fresh —
  what actually happens on every app startup) confirmed the row is found by
  path and a full discovery pass leaves exactly one row with its original
  `job_id` unchanged, nothing re-enqueued. Captured permanently as
  `test_pre_existing_row_is_recognized_not_duplicated` in
  `tests/integration/test_stable_identity.py`. Full suite: 232 passed, 19
  skipped.

---

## File identity is now stable across edits and renames

A design review of the re-indexing/change-detection model turned up a real
bug: `job_id` was derived from file content, which broke the exact thing it
exists to support.

- **Root cause.** `discoverer/domain/hashing.py`'s `compute_file_hash`
  hashed `size + mtime + first 8KB of content`, and that value *was*
  `job_id` — the `metadata` table's primary key, and the seed every chunk
  and vector id is deterministically derived from
  (`chunk_vector_id(job_id, image_index, chunk_index)`). Two consequences,
  both silent: editing a file's content changes `job_id`, so the previous
  version's `metadata`/`chunks`/`vectors` rows were never cleaned up —
  **every real edit left a stale, permanent duplicate index entry behind**
  (only the transient `jobs` row was ever cleared, per an existing comment
  in `JobsBuffer.save`). And because a rename doesn't change content,
  `job_id` stayed the same, discovery's `exists(job_id)` check skipped it,
  and the old `path` column was **never updated** — search, citations, and
  "Open file" kept pointing at a location that no longer existed. Separately,
  the 8KB-prefix hash could miss a real edit deep in a large file when size
  and mtime didn't move (a tool that preserves timestamps), which is a
  false-negative, not just a slow path.
- **Fix.** `job_id` is now an opaque surrogate key (`uuid4().hex`), minted
  once and never recomputed. Identity moved to `MetadataDB`, matched by a
  new normalized-path column (`path_normalized`, unique-indexed — handles
  Windows silently stripping trailing dots/spaces from filenames, and
  case-insensitive-but-case-preserving filesystems). A new `content_hash`
  column (full file content, streamed — not the old 8KB-prefix trick) is
  used *only* for change detection, never identity. Discovery
  (`DiscoveryProducer.seed`) now runs a cost-ordered funnel per file:
  unchanged size/mtime → skip; changed stat but same content hash → update
  the stored stat, skip; content hash changed → re-index **under the same
  `job_id`**, after clearing its existing chunks/vectors first (an upsert
  alone can't remove chunks that no longer exist if the new version is
  shorter — a shrunk document would otherwise leave stale trailing chunks
  forever). A file with no path match is resolved only after the whole scan
  finishes: if it shares a content hash with a path that vanished from the
  same scan, it's a rename (`MetadataDB.update_path` — the same method the
  organization agent already used for its own moves), not a new file; two
  files that happen to share content while both stay present are correctly
  kept as distinct entries, not merged.
- **Also added:** a `pages(job_id, page_number, content_hash)` table,
  populated by `StorageWorker` from chunk text it already has (no extra
  extraction pass). **Collection only** — nothing yet skips re-processing an
  unchanged page on re-index, because that needs each page's `chunk_index`
  range to stay fixed regardless of how many chunks neighbouring pages
  produce, which the pipeline doesn't guarantee today (`chunk_index` is a
  running counter across a whole document's pages). Editing one page of a
  large PDF still re-embeds the whole document; the hash data exists now so
  that fix won't need a second schema migration later.
- **Debounce** (`WorkerConfig.discovery_debounce_seconds`) exists to skip a
  file that's still mid-write, but defaults to **off** (`0.0`) — this
  pipeline is a one-shot manual scan (Add folder / Sync now), not a live
  watcher, and a nonzero default made the common case worse (save a file,
  click Sync, it silently doesn't appear for several seconds) to guard
  against a scenario that mainly applies to continuous file-event watching,
  which doesn't exist here. Caught by the integration suite itself: the
  first version of this change (5s default) broke 4 existing tests because
  freshly-created test fixtures were always "recently modified."
- **Nothing else in the pipeline changed.** Extraction, image/VLM analysis,
  embedding, and all of `modules/retrieval/` only ever operate on whatever
  `job_id` they're handed — none of them care how it was generated. Zero
  changes to any of those files; only discovery, the `MetadataDB`
  port/adapter, and the storage stage's new page-hash write changed.
- **Verified:** `tests/integration/test_text_pipeline.py` and
  `test_image_pipeline.py` (unmodified) pass — the whole existing
  discover→extract→embed→store→retrieve path is unaffected. New
  `tests/integration/test_stable_identity.py`: a real content edit reuses
  the same `job_id` and leaves no stale trailing chunks when the new content
  is shorter; a real rename preserves both `job_id` and every existing
  vector id (zero re-embedding); two files with identical content at
  different paths stay two distinct entries. Full suite: 231 passed, 19
  skipped.

---

## Opening an Ask citation on a slide jumped to the wrong page

Search opened .pptx results correctly while Ask, on the same document, landed
somewhere unrelated — the difference being that Search passes the matched
text and Ask has only a page number.

- **Root cause was in the dialog, not the route.** The route answers Ask's
  parameters correctly (all five sampled citations highlight). But the dialog
  did `setPage(result.page)` on every response, and that number is on the
  *render* scale while the request is interpreted on the *index* scale. The
  refetch therefore resolved a different chunk and moved the view. Measured:
  a citation on index page 121 renders slide 38 correctly, then the refetch
  landed on slide 9; index 247 renders slide 74, refetch landed on 24. PDFs
  hid this completely by having both scales agree.
- **Fix:** what to fetch is now tracked separately from what came back, as
  `{page, anchor}`. Opening is an anchored request (carries jobId/text, may
  relocate); page turns are plain anchorless requests for an absolute page,
  because a reader who navigates away wants that page, not another hunt for
  the passage. Nothing feeds a response back in as a request.
- The "couldn't find that passage" line is now shown only while still on the
  passage's own page — paging away yields no highlights by design, and
  claiming failure there was simply untrue.

---

## Preview: works on slides, reachable from Search, and big enough to read

Three reports from using the desktop app: opening a .pptx result landed on a
completely unrelated slide, Search's Open button still dumped the file on the
OS viewer at page one, and the preview window was too small to read.

- **A stored page number is not a render page number.** The .pptx indexes as
  pages 1..248 while MuPDF renders it as 75, because the extractor paginates
  on its own scale. Clamping that number pinned every later citation to the
  last slide. The page is now only a hint: when the passage isn't there,
  `_page_containing` scans for it and renders where it actually is. Measured
  on real citations: indexed 247 -> slide 74, 121 -> 37, 74 -> 24.
- **Highlighting silently did nothing on slides.** `add_highlight_annot`
  raises "is no PDF" on the office formats MuPDF renders but cannot annotate,
  and the per-box guard added with the zero-width fix swallowed it — 59 times
  in one log. Non-PDF documents are now converted with `convert_to_pdf()`
  before rendering, which makes the annotation layer available for every
  format the extractor accepts. Four of five sampled slides went from 0
  highlights to 2/4/3/16; the fifth genuinely has no matching text (its chunk
  came from a screenshot embedded in the slide), and the dialog says so.
- **Search opens at the passage now**, like Ask's citations. The dialog moved
  to `components/shared/document-preview-dialog.tsx` and takes a plain
  `{path, pageNumber, jobId, text}` target, so both features share it rather
  than growing a second copy. Search passes the matched chunk text, letting
  the server locate the passage directly. "Open file" inside the dialog still
  hands off to the OS viewer.
- **The dialog is near-fullscreen** (94vh × 96vw). It is a document reader;
  the old size rendered a page too small to actually read.
- **Verified:** PDF swept over all 44 pages — 0 failures, unchanged. pptx
  sampled across its claimed range. `pnpm build` clean.

---

## Organization can now actually organize

Organization proposed a tree and stopped there — it never moved a file, and
nothing in the UI said so. The agent had `execute()` and `undo()` implemented
and working; no route called either, and no control offered them, so the
capability was unreachable.

- **`POST /organize` now returns a `planId`.** `plan()` pauses at the agent's
  approval interrupt, and `execute()` must resume *that same* LangGraph
  thread. Its checkpointer is a `MemorySaver` owned by the agent instance, so
  the agent is held server-side between the two calls, keyed by that id, in a
  bounded map (8 plans) rather than rebuilt — a rebuilt agent has no paused
  thread to approve. An unknown or evicted id returns 404 telling the caller
  to analyse again.
- **`POST /organize/apply`** approves the plan and performs the moves;
  **`POST /organize/undo`** reverses them from the execution journal. Both are
  desktop-only: they act on a local filesystem, which cloud tenants do not
  have, so cloud stays analysis-only and keeps the shared response shape.
- **UI:** an Apply button appears once a plan exists, behind a confirmation
  dialog that states the exact counts and that the action is reversible; Undo
  appears after a run that left a journal. Re-analysing clears the undo offer,
  since those plans describe a layout no longer on screen.
- **Undo now restores the layout, not just the files.** Restoring every file
  left the created folders standing empty. `IFileOps` gained
  `remove_empty_dir` — the one deletion the port allows, and the narrowest:
  `rmdir` refuses a non-empty directory itself, so the check and the removal
  are one atomic step and anything still holding a file is left alone.
  Implemented in both `LocalFileOps` and `InMemoryFileOps`.
- **Verified** end-to-end against a throwaway folder: 4 files clustered into
  Computer Vision / Neural Networks / Finance, applied (4 moved, 0 failed),
  then undone (4 restored) back to exactly the original flat layout with no
  leftover folders. Double-undo returns 409, unknown plan 404.
  `pytest tests/unit` is 221 passed.

---

## One zero-width box could lose a whole citation page

Opening a citation on page 33 of a 44-page deck failed with "Couldn't render
that page: bad quads entry"; the other 43 pages were fine.

- **Root cause:** `page.search_for()` returns one box per line, and where a
  line wraps it can return a *degenerate* one — measured on that page as
  `Rect(80.64, 223.66, 80.64, 237.72)`, zero width. `add_highlight_annot`
  rejects it with `ValueError: bad quads entry`, and `_highlight` drew boxes
  in an unguarded loop, so that single bad entry aborted the render. Six
  perfectly good boxes were sitting in the same list.
- **Fix:** drop empty/infinite rects before drawing, and guard each
  annotation so one unusable box can't cost the page. The page still reports
  how many boxes were actually drawn via `X-Highlights`.
- **Verified:** swept all 44 pages against the running API — 1 failure
  before, 0 after; page 33 now returns `200` with `X-Highlights: 6`.

---

## Organize: a stray brace threw away every good taxonomy

Organization intermittently returned "PDF files" / "PPTX files" rationalised
as "Grouped by file type." — while the same folder, analysed moments later,
clustered correctly as "Computer Vision" and "Recommender Systems". It looked
like the LLM was failing or rate-limited.

- **Root cause: a JSON parsing bug, not the model.** The model's answer was
  perfect every time; it just intermittently appended one stray closing brace
  after the object, observed verbatim as `...}]}}`. `_parse_scheme` located
  the payload with `text.find("{")` .. `text.rfind("}")`, and `rfind` grabs
  the *stray* brace, so `json.loads` raised `Extra data`, the scheme was
  discarded, and `_fallback_scheme` grouped by extension instead. A correct
  taxonomy was being thrown away over one character.
- **Fix:** `_json_object` walks the braces from the first `{` and stops at the
  one that closes it, ignoring braces inside string literals (so a folder name
  or rationale containing `{` cannot end the scan early) and honouring escape
  sequences (Windows paths arrive as `D:\\215179\\test\\...`). Anything after
  the object — a stray brace, trailing prose — is now ignored rather than
  fatal. Truncated output still returns `None` and falls back, as before.
- **The fallback also announced nothing**, which is what made this look like
  model flakiness rather than a bug: a discarded parse was indistinguishable
  from the model genuinely deciding those files belong together. It now
  reports itself through the existing `warnings` channel that
  `OrganizeResponse` already carries to the UI, naming which case occurred —
  no model configured, versus the call returning nothing usable. `warnings`
  has no reducer in `domain/state.py`, so the node carries forward the entries
  `profile_files` set instead of overwriting them.
- **Verified:** against the verbatim malformed output (`Extra data` before,
  both folders parsed after) and live over HTTP — `POST /organize` now returns
  `Computer Vision` and `Recommender Systems` consistently across repeated
  runs, with no warnings. Forcing `llm_client = None` returns the fallback
  plus "Grouped by file type because no language model is configured."
  `pytest tests/` is 227 passed, 19 skipped.

> Note for anyone running the suite: `tests/integration/test_text_pipeline.py`
> runs against `METADATA_DATABASE_URL`, which is the database the desktop app
> itself uses, and its cleanup truncates the tables. Running the full suite
> clears your local index (files on disk are untouched; re-index to rebuild).
> Point `METADATA_DATABASE_URL` at a scratch database before running it.

---

## Citations open the source at the cited passage, highlighted

Ask's sources were clickable but landed you nowhere useful: clicking one
called `platform.openFile()`, which hands the path to the OS viewer and opens
page one with nothing marked -- leaving the reader to hunt for the sentence
the answer had just quoted. No external viewer can be asked reliably to open
at a page *and* highlight specific text, so the page is rendered instead.

- **New `GET /preview/page` (desktop API only)** renders one page of an
  indexed document as a PNG with the cited passage highlighted. It returns an
  image rather than JSON so the UI can show it directly, and reports where it
  landed in `X-Page` / `X-Page-Count` / `X-Highlights`. Rendering lives on the
  server because it needs both the PDF engine (`pymupdf`, already the
  extractor's dependency) and the stored chunk text.
- **New `CitationPreviewDialog`** in Ask, built on the existing `Dialog`
  primitive. Opens on the cited page, supports Previous/Next and arrow keys,
  and still offers "Open file" for the real thing.
- **Found and fixed a real bug while wiring this: `vectorId` is not safe to
  use from the browser.** It is a 64-bit integer, but `types.ts` types it
  `number` and `JSON.parse` rounds anything past 2^53 --
  `6633491387699310345` arrives as `6633491387699311000`, matches no chunk,
  and the page renders with **nothing highlighted**. Nothing had used
  `vectorId` for lookups before, so this was latent. The route resolves the
  passage by `jobId` (a string, survives the trip) plus page number instead;
  `vectorId` stays supported for callers that can carry an exact integer.
- **CORS now exposes `X-Page`, `X-Page-Count` and `X-Highlights`.** Custom
  response headers are invisible to browser JS otherwise, so the viewer could
  not page or warn without this.
- **Opens directly on the cited page.** Starting at page 1 and correcting via
  an effect fired a throwaway render of page 1 on every open -- a real cost,
  since each render opens and rasterises the PDF server-side -- and flashed
  "not on this page" before the right page arrived.

Cloud is unchanged and has no equivalent: a tenant's files live in object
storage, so resolving them needs a different lookup than the local
metadata-path check this route performs.

**Verified in the running app**, not by inspection: asked a real question,
clicked a real citation, and confirmed the dialog opened on page 38 of 44 with
8 highlight boxes drawn and Next advancing to 39. Also confirmed the route
refuses a path that is not indexed (404 for `C:\Windows\win.ini`), clamps an
out-of-range page, and that `POST /organize` still returns its clusters.

---

## Library rename + real empty states for Search and Ask

UI/UX only, no backend changes.

- **"Analyze Organization" → "Organize Library"** on all three occurrences
  (the toolbar button in both desktop and cloud Organization views, and the
  empty-state CTA). Left the in-flight label ("Analyzing…") unchanged --
  the action itself is still read-only clustering, not a reorganization.
- **Search and Ask now show a real "nothing indexed yet" empty state**,
  with an "Add Folder" button that opens the folder picker directly
  (desktop) or points to Library's Drive connection flow (cloud).
  **Found and fixed a real, pre-existing bug while wiring this**: Search's
  existing empty-state check read `apiClient.listSources()`, which is
  permanently fixture-backed (`lib/api/index.ts`'s own comment: "Library
  never calls them at all... there's no real endpoint shaped like this
  interface expects") -- it always resolved to a non-empty fixture
  (`INDEXING_COMPLETED`, a fabricated "D:\Shared\Compliance" source), so
  that empty state could never actually fire regardless of real indexing
  state. Ask had no such check at all before this pass.
- **New `useHasIndexedContent()`** (`features/library/hooks/`) — the one
  real answer to "is there anything to search/ask over," branching on
  `cloudModeEnabled`: desktop reads `useLibrary()`'s `sources` (the same
  persisted store Library itself renders); cloud reads `useCloudIndex()`'s
  status. Shared so Search and Ask can't drift on what "nothing indexed"
  means between the two.
- **New `NoIndexedContentEmptyState`** — one shared empty-state component
  for both pages, so the copy and the CTA can't diverge. Desktop's CTA
  calls `useLibrary().addFolder()` directly (the same action Library's own
  empty state and toolbar button use); cloud's CTA points to Library,
  matching `CloudIndexPanel`'s own established copy for the equivalent
  "not connected" state rather than inventing new cloud wording.
- Search's existing "N sources still indexing" banner is now real too
  (previously driven by the same fixture) and scoped to desktop only --
  cloud has no per-source concept to show a count of.

**Verified:** `SearchPage.test.tsx` updated to seed the real
`useLibraryStore` instead of mocking the dead `listSources` call (the fix
this test now actually exercises); `pnpm test` 20/20 passing,
`tsc`/`lint`/`build` all clean. Live, through the real running UI: cleared
Library's real persisted state and confirmed both Search and Ask show "No
documents indexed yet" / "Add a folder to get started." / "Add Folder";
reseeded a real source and confirmed both pages correctly fall back to
their normal (composer/search bar) view. Confirmed the "Organize Library"
rename renders in both toolbar locations and the empty-state CTA.

---

## Ask page: consistent conversation layout, timestamps, clearer sources

Visual/structural pass only — same `useAsk`/`AskTranscript` streaming
plumbing, same composer, no backend changes.

- **`AskEntry` rewritten** to render the question and the answer as two
  message blocks sharing one layout (avatar + name + timestamp + content)
  instead of a muted question heading above notebook-style prose. Both
  sides now read as one consistent conversation.
- **Avatars**: the assistant uses OmniFile's existing icon mark (already
  added to `assets/branding` for the Home page redesign); the user gets a
  plain neutral circle with a generic person icon — no fabricated identity,
  since there's no real per-user account system yet.
- **Timestamps**: `AskTurn` gained `createdAt` (set once, client-side, at
  submit time in `useAsk` — this is session-only state, nothing persisted
  server-side to source a "real" timestamp from otherwise). Shown as
  "Today, 3:14 PM" or a short date for older turns.
- **Sources**: promoted from small inline pills into a labeled "Sources
  (N)" section with one row per citation — file-type badge (reusing
  Search's `file-type.ts`), filename, page/section — each still opening
  the real file via the same `platform.openFile` call as before.
- **New `AskAboutCard`**: static, non-interactive context for new users
  ("Ask questions about your indexed documents..."), shown in a slim right
  rail (`lg:` breakpoint and up, matching `HomePage`'s existing responsive
  convention) alongside the transcript. Purely informational text, not a
  feature surface, so it can't imply functionality that isn't there.
- **Deliberately not added**: like/dislike, an overflow menu, or a
  "Suggested Questions" panel — none has a backend to act on. A control
  that does nothing is worse than no control, the same reasoning already
  applied to the Search Inspector's cloud-actions gap.

**Verified:** `pnpm test` 20/20 passing, `tsc`/`lint`/`build` all clean
(same 4 pre-existing warnings, no new ones). Live, through the real
running UI against a freshly indexed folder: asked "What is a digital
twin?", got a real streamed answer citing `twin_notes.txt`; confirmed via
DOM inspection — exactly one avatar image, zero like/dislike elements,
zero overflow-menu buttons, no "Suggested Questions" text anywhere on the
page, and the source row rendering its file-type badge. The About card
was confirmed present (and correctly hidden below the `lg` breakpoint,
matching intent) by resizing the viewport live.

---

## Cloud: Organization (AI clustering) view, closing the last parity gap

**Context:** the third and final missing-functionality item from the
desktop/cloud feature-parity pass — Library's Organization view (read-only
AI clustering, the newest desktop feature at the time of that pass) had no
cloud counterpart.

**Why this one could wait for the previous entry's fix first:** desktop's
`POST /organize` requires a real, currently-existing folder path on disk.
Before this pass, cloud's Drive downloads landed in an untracked
`tempfile.mkdtemp()` that nothing cleaned up in a predictable way — usable
by accident, not something to build a feature on. The previous entry's fix
(`TenantServices.last_drive_temp_dir`, cleaned up in a bounded, deliberate
way) made the tenant's downloaded folder a reliable thing to point the
organization agent at.

**Fix:** `apps/api_cloud/routes/organize.py` (new) — same `plan()`-only
contract as desktop (nothing calls `execute()`/`undo()`; no files ever
move), pointed at `TenantServices.last_drive_temp_dir` instead of a
request-supplied path, since cloud has exactly one Drive folder per tenant
and nothing for a client to choose. 400s if nothing has been indexed yet, or
if an index is still running (analyzing a half-downloaded folder would
produce a nonsense/incomplete cluster proposal).

`OrganizeFileOut`/`OrganizeFolderOut`/`OrganizeResponse` moved into
`apps/api_shared/wire.py` (same pattern as the previous entry's Settings
models and Milestone 6's search/ask contracts), with an
`OrganizeResponse.from_scheme()` helper both apps' routes call instead of
each hand-building the same nested list comprehension; desktop's
`apps/api/routes/organize.py` refactored to use it, no behavior change.

**Frontend:** `LibraryPage`'s cloud body gained the same List/Organization
tab structure desktop already has (previously cloud rendered only
`CloudIndexPanel`, with no tabs at all). The empty/analyzing/populated
states were extracted out of desktop's inline JSX into a shared
`OrganizationView` component so both modes render identically off
`OrganizationTree` — not two implementations of the same three states.
New `analyzeCloudOrganization()` (`real-organize.ts`, no path argument,
`credentials: getFetchCredentials()`) and `useCloudOrganize()` hook mirror
desktop's `analyzeOrganization()`/inline state, minus the per-source
`Promise.all` desktop needs and cloud doesn't (one tenant, one folder,
one call). "Analyze Organization" is disabled until an index has actually
completed (`discoveryDone && !active`, the same gate `CloudIndexPanel`
already uses for its own "Completed" badge).

**Verified:** `tests/unit/test_drive_routes.py::test_organize_400_when_nothing_indexed_yet`
(passed — the reachable-without-a-real-Drive-account case); `tsc -b --noEmit`
and `eslint .` clean, same 4 pre-existing warnings, no new ones. Desktop
import isolation reconfirmed. **Not live-verified**: analyzing a real,
successfully-indexed Drive folder needs a real signed-in browser session and
real Drive content, unavailable in this environment — see the manual test
plan handed back with this pass.

Commit: (pending)

---

## Search UI: result hierarchy, file-type colors, image thumbnails

Visual/structural pass over Search's results list and Inspector panel —
same two-column `SearchWorkspace` layout, same search bar, same
search/metadata/Open/Reveal/Copy Path functionality. No backend changes.

- **New `features/search/lib/file-type.ts`** — one place mapping a file
  extension to a label, a `lucide-react` icon, and a fixed identity color
  (red=PDF, blue=Word, orange=PowerPoint, green=CSV, purple=image,
  slate=plain text — the same convention Explorer/Office file icons use).
  Both `ResultRow` and `InspectorPanel` had their own inline
  `extensionOf`/`fileNameOf` duplicated before this; consolidated.
- **Result rows**: colored file-type badge replaces the flat mono-color
  tag; per-file match count added (`group.chunks.length`, already
  computed, just not shown before); highlight styling bumped from
  `font-semibold` to `font-bold` at higher background opacity for
  "highlight the searched term more clearly."
- **Image thumbnails**: `PlatformAdapter` gained `getAssetUrl(reference)` —
  the desktop adapter uses Tauri's `convertFileSrc` (already permitted by
  `tauri.conf.json`'s CSP `img-src ... asset: https://asset.localhost`,
  unused until now) to turn a local path into a loadable `<img src>`; the
  web adapter returns `null` (no filesystem to read from a browser tab).
  An image result shows the real thumbnail when available, the purple
  file-type icon otherwise — never a broken image or a placeholder box.
- **Inspector panel**: reordered fields to the requested hierarchy (Path →
  Modified → Indexed → Page → Section → Type → Matched text), added the
  same file-type badge as the results list, and split the pane into an
  independently-scrolling content area plus a `shrink-0` action bar so a
  long matched-text passage can never push Open/Reveal/Copy Path off
  screen.
- **Desktop and cloud both verified** to use the identical three actions
  (Open, Reveal in Folder, Copy Path) — confirmed neither
  `apps/api_cloud`'s search response nor any platform adapter has a Drive
  link to wire up "Open in Google Drive"/"Copy Link" with, so those were
  **not** added (would be new, unimplemented functionality, not a UI
  change). Documented as a known gap in `docs/UI_ARCHITECTURE.md` rather
  than silently dropped or faked.

**Verified:** `pnpm test` — 20/20 passing (all pre-existing
highlight/group-results/selection/SearchPage tests still green against the
new components). `tsc`/`lint`/`build` all clean. Live, through the real
running UI against a freshly indexed folder: a `.txt` result showed the
slate TXT badge, 4 highlighted occurrences of the query term, and "1
match"; a `.png` result — indexed and VLM-captioned for real — showed the
purple image badge (thumbnail correctly absent in this browser-tab test
environment, which has no Tauri asset access, confirming the fallback path
rather than a broken image); the Inspector showed all six metadata fields
in the requested order plus the three real actions. Cloud backend
reconfirmed importable and unaffected (`apps/api_cloud.main` loads clean);
Search/Inspector have zero mode-specific code, so this applies identically
to both without a separate cloud pass.

Commit: `452dfd4`

---

## Home page: restyled to match the approved reference design

Visual/structural pass only — no functional, routing, or data changes to
the Home page added previously; every value it shows still comes from the
same real state (Library's `sources`, `/settings`, the shared ask/search
session stores).

- Hero: OmniFile's icon mark (added to `assets/branding`, previously
  unused anywhere) above "Your knowledge, **one question away**" (second
  clause in the brand primary color) and the approved subtitle copy. Search
  box restyled to match the reference's rounder, taller, higher-shadow
  language.
- Added the reference's two "Search"/"Ask" quick-action cards below the
  input. Real navigation, not decorative — clicking either also syncs the
  hero's launch mode so the input matches whichever screen you land on.
- `StatCard` reworked to match the reference's 4-card layout precisely,
  including its own inconsistency: a colored status dot on 3 of 4 cards
  (Library, Last synced, System) but a plain caption on Documents. Split
  the previous single `detail` prop into `caption` (plain) and `status`
  (dot + tone) so that distinction is explicit in the component's API.
- Sidebar restructured: Settings moved below a divider under the primary
  nav group, alongside a new "Help & Support" row and a branding footer
  ("OmniFile" / "Your knowledge, one question away.") matching the
  reference layout. Help & Support is deliberately **not** a link or
  button — no route/destination exists for it yet, and rendering it as
  clickable would imply functionality that isn't there. Confirmed this
  choice with the user before implementing rather than guessing.

**Verified:** tsc clean, lint 0 errors, production build clean (icon mark
bundles correctly). Exercised live — heading/subtitle render verbatim, all
4 stat cards show correct values and phrasing against seeded Library data,
sidebar shows the primary/secondary nav split with the branding footer,
and the Search quick-action card navigates to the real Search screen via
the same shared query store as before this pass.

Commit: `1898d06`

---

## Cloud: indexing cancel + per-tenant Settings AI section (feature parity)

**Context:** continuing the desktop/cloud feature-parity pass below, two of
the three gaps it identified as missing (not buggy) functionality.

**1. No way to cancel an in-progress cloud indexing run.** Newly relevant:
the previous entry means Drive indexing can now actually hit slow,
rate-limited VLM calls the same way desktop's image indexing does, which is
exactly what desktop needed a cancel action for.

**Fix:** `POST /index/cancel` (`apps/api_cloud/routes/index.py`) stops the
tenant's active run via `engine.stop()` — a real drain (every worker thread
joined, so an in-flight VLM call finishes first), a safe no-op if nothing is
running, same semantics desktop's `DELETE /index` already relies on. Cloud
has no per-path "remove folder" concept (one tenant, one Drive folder), so
cancelling is the whole capability needed, not cancel-then-delete.
`CloudIndexPanel` shows a "Cancel indexing" button while a run is active.

**2. Cloud had no `/settings` route** (AI provider/model/temperature),
already flagged as open work in `apps/api_cloud/HANDOFF.md`'s "Next
milestone" section.

**Fix:** `apps/api_cloud/routes/settings.py` (new) — same
`GET/POST /settings` + `POST /settings/test-connection` shape as desktop,
but scoped per-tenant instead of one process-wide config.
`TenantServices` gained `generation_config`/`retrieval_config`/`provider`
fields (same defaults desktop's `app.state` starts with — `GenerationConfig()`
→ Groq), mutated in place on `POST /settings` so it actually rebuilds that
tenant's `AnswerService` (matches desktop's own `_rebuild_answer_service`
reasoning — a value nobody reads isn't a real settings toggle).

`SettingsIn`/`SettingsOut`/`TestConnectionResult` moved into
`apps/api_shared/wire.py` (byte-identical shape between the two apps — same
pattern Milestone 6 used for search/ask) with desktop's route refactored to
import them instead of duplicating; no behavior change there.

**One real, separate bug found while wiring the frontend:** `real-settings.ts`
never sent `credentials`, unlike `real-search.ts`/`real-ask.ts`. Harmless
against desktop's cookie-less `apps/api`, but would have silently failed
CORS against cloud's credentialed `apps/api_cloud` the same way the earlier
"Desktop Search/Ask: fixed Failed to fetch" bug did — fixed by calling
`getFetchCredentials()` like the other two clients already do.
`SettingsPage`'s AI/Advanced sections now render in both modes, gated on
"signed in" (cloud) / "always" (desktop) instead of "desktop only"; the
`["settings"]` query key gained `cloudModeEnabled` so switching modes can't
show one mode's cached config while the other is active.

**Verified:** `pytest tests/unit/test_cloud_settings_routes.py` — 4 passed
(auth required, fresh-tenant defaults, `defaultTopK` update persists,
provider-switch resets to that provider's defaults). A 5th cross-tenant
isolation test was removed after it reliably hit this environment's already-
documented Python 3.14 native access-violation on a second real
embedding-model load in one pytest process (see HANDOFF.md's "Known
issues") — not a defect in this feature; tenant isolation is already
structurally proven by `test_cloud_tenant_isolation.py` for the same
`TenantServiceRegistry` every field here rides on. `tsc -b --noEmit` and
`eslint .` both clean, same 4 pre-existing warnings, no new ones. Desktop
import isolation reconfirmed (`import omnifile.apps.api.main` still loads
zero `api_cloud` modules). Not live-verified against a real Groq/Ollama
round-trip or a real signed-in browser session in this environment — see
manual test plan.

Commit: `c63fdb2`

---

## Cloud/Drive: two bugs found during a desktop/cloud feature-parity pass

**Context:** a verification pass checked whether the cloud (Google Drive)
backend has kept up with recent shared-core work, specifically VLM image
indexing (Milestone 7/8). It reuses the desktop app's indexing engine
unchanged, so the question was whether anything Drive-specific silently
excluded images.

**1. Standalone images were never downloaded from Drive, so they were never
VLM-indexed.** `apps/api_cloud/drive_client.py`'s `SUPPORTED_EXTENSIONS`
(`.pdf .docx .ppt .pptx .txt .md .csv`) predates VLM image indexing (written
in Milestone 3, images landed in Milestone 7) and was never revisited —
`drive_ingest.py` silently skipped every `.jpg/.png/...` file in a connected
folder before it ever reached the shared pipeline. Embedded images inside a
downloaded PDF/PPTX were unaffected (the shared extractor pulls those out
regardless of the top-level whitelist) — only Drive files that are images in
their own right were missed.

**Fix:** added the same image extensions desktop's own discoverer whitelist
uses (`modules/discoverer/infrastructure/discoverer.py`:
`.jpg .jpeg .png .gif .bmp .webp .tiff`) to `SUPPORTED_EXTENSIONS`, and
corrected `ingest_drive_folder`'s docstring, which described images as
unsupported.

**Verified:** `tests/unit/test_drive_ingest.py::test_ingest_skips_unsupported_files`
was asserting `.jpg` gets skipped — that premise is now wrong by design, so
its fixture was changed to a genuinely unsupported extension (`.zip`); added
`test_ingest_downloads_standalone_images` asserting `.jpg`/`.png` are
downloaded unchanged. Full end-to-end proof (a Drive-hosted image found by
Search, cited by Ask) needs a live Google account and is listed under manual
verification, not run here.

**2. `/index` leaked a temp directory on every call.** `routes/index.py`
downloads each Drive folder into `tempfile.mkdtemp(prefix="omnifile_drive_")`
before indexing, but nothing ever deleted it — every re-index (a user syncing
their Drive folder repeatedly) left another directory behind for the life of
the process.

**Fix:** `TenantServices` gained `last_drive_temp_dir` (set after each
successful download); `start_index` now removes the *previous* run's
directory — safe because `indexing_engine.stop()` (called immediately
before) joins every worker thread first, so nothing can still be reading
from it — before creating the new one. This bounds the leak to at most one
directory per tenant at a time instead of unbounded growth; the very last
directory before a process shuts down is still not cleaned up, a much
smaller residual issue than before, called out below rather than solved with
a bigger shutdown-hook change out of scope for a bug-fix pass.

**Verified:** `pytest tests/unit/test_drive_client.py tests/unit/test_drive_ingest.py`
(24 passed); import isolation re-checked (`omnifile.apps.api_cloud.routes.index`,
`.tenant_services`, `.drive_client`, `.drive_ingest` all import cleanly). Not
live-verified against a real multi-run Drive session in this environment (no
`CLOUD_DATABASE_URL`/Google credentials configured here) — see manual test
plan.

---

## Home page (new feature)

**What:** a new default landing route (`/home`) replacing the previous
redirect-straight-to-Search behavior. One Ask/Search launcher up top, a
knowledge-base status grid below.

**Every element reads from state that already exists elsewhere** — this
was designed by first listing what's real (Library's persisted `sources`
store, `/settings`, backend health, the shared ask/search session stores)
and cutting anything that wasn't:
- **Launcher:** one input with an Ask/Search mode toggle. Ask mode calls
  the exact `useAsk().submit()` the Ask page's own composer calls; Search
  mode writes into the same shared `search-store` query. Landing on
  `/ask`/`/search` afterward shows the real result already in progress —
  not a second, disconnected submission.
- **Status grid (desktop):** Libraries, Documents, Last synced, System
  status — each computed from `useLibrary()`'s `sources` (the identical
  store Library's own screen renders) and the real `/settings` response.
  Zero libraries → an honest empty state with the real Add Folder action,
  not four zero-value cards.
- **Cloud mode:** a simpler two-card variant from `useCloudIndex`/
  `useDriveConnection`, mirroring `CloudIndexPanel`'s own data.
- **Deliberately not included:** "recently opened documents" and "recent
  searches" — neither is tracked or persisted anywhere in the app today,
  so either would have been fabricated content. Added when real tracking
  exists, not before.

Extracted `LibrarySourceRow`'s local relative-time formatter into
`lib/utils.ts` (`formatRelativeTime`) so Home's "Last synced" card and
Library's own rows can't drift in phrasing.

**Verified live:** tsc clean, lint 0 errors, production build clean.
Exercised through the real running UI — Ask and Search launches both
navigate and show the real result via the shared session stores; clicking
the Libraries card lands on Library showing the identical source list Home
computed its numbers from; the zero-libraries empty state renders with no
fabricated stats.

Commit: `656e61a`

---

## Library: Organization view (new feature)

**What:** Library's toolbar gained a **List / Organization** toggle. The
Organization view shows an expandable semantic tree of AI-proposed file
clusters (name, one-line rationale, member files), generated on demand by an
**Analyze Organization** button. Clicking a file opens it exactly like List
view. Nothing on disk moves — this is a read-only clustering view.

**Why this shape:** the existing LangGraph organization agent
(`modules/agentic/`) already had a full plan → approve → execute → undo
workflow for actually reorganizing files, with `agent.plan()` producing a
`Plan.scheme: list[SchemeFolder]` — proposed clusters over the *real,
currently-valid* file paths, before any move happens. The Organization view
calls only `plan()`, never `execute()`/`undo()`, so it's a strict view over
the existing agent output rather than a new organizing mechanism.

**API:** new `POST /organize` (`apps/api/routes/organize.py`) — request
`{"path": string}`, response `{"folders": [{"name", "rationale", "files":
[{"path","name"}]}], "warnings": [string]}`. Builds a fresh
`OrganizationAgent` per call (no server-side session state) and returns
`plan.scheme` directly.

**UI:** `OrganizationTree.tsx` (new) reuses the same disclosure pattern
already used for Library's failed-files list — chevron rotate + conditional
render — rather than introducing a tree component. The List/Organization
toggle uses the existing `Tabs` primitive (`components/ui/tabs.tsx`), unused
elsewhere until now. `real-organize.ts` (new) is the API client, following
the same `asJson`/error-shape convention as `real-library.ts`.

Since Library can have multiple Sources (folders) and the agent operates on
one folder at a time, Analyze Organization calls `/organize` once per
current Source and concatenates the resulting cluster lists — no
cross-source merge logic; a cluster name that happens to repeat across two
Sources just renders as two separate tree nodes.

---

## Open File: fixed "Not allowed to open path"

**Symptom:** every Open action failed with `Not allowed to open path:
<path>`, for every file type.

**Root cause** (from `tauri-plugin-opener`'s own source, not inferred):
`opener:allow-open-path` grants permission to *call* `open_path`, but its
own permission description says *"without any pre-configured scope"* — the
command then checks the requested path against an allow/deny scope built
from the capability's own config, and with no scope entries that check
denies every path.

**Fix:** `src-tauri/capabilities/default.json` now grants
`opener:allow-open-path` with an explicit `{"path": "**"}` scope. Left
unrestricted deliberately: the folder picker (`dialog:allow-open`) already
lets a user select any folder on disk, so scoping Open to a fixed prefix
would be inconsistent with what Library can already index.
`reveal_item_in_dir` performs no scope check at all in the plugin's own
command body, so it's left as a bare permission string.

**Verified:** the capability is valid per the plugin's own ACL schema
(`cargo build` regenerates and validates the resolved ACL at build time; a
malformed scope fails the build) — rebuilt clean. Launching an OS default
application isn't observable by anything available in this environment, so
this one still needs a manual click to confirm end to end for each file
type (PDF, Office, image, text).

Commit: `598b226`

---

## Desktop Search/Ask: fixed "Failed to fetch"

This took several wrong turns before landing on the real cause; documented
in full because two prior commits address real (but not *this*) problems.

**Symptom:** Search and Ask failed with a bare `Failed to fetch` in the
native Tauri app, while `curl` against the same endpoints succeeded.

**Root cause, confirmed by an A/B test in one browser** (same origin, same
backend, same moment): the shared `real-search.ts` / `real-ask.ts` sent
`fetch(..., { credentials: "include" })` unconditionally. Only **cloud**
mode needs that — `apps/api_cloud` sets `allow_credentials=True` for its
session cookie. **Desktop**'s `apps/api` deliberately does not, having no
cookies or session at all. Per the CORS spec, a response is rejected
whenever the request's credentials mode is `"include"` and
`Access-Control-Allow-Credentials` isn't `"true"` — regardless of whether
any cookie exists — so every desktop call was blocked: Search on the
response, Ask at the preflight. A stale comment in `real-search.ts` had
claimed `"include"` was *"a harmless no-op against desktop's cookie-less
apps/api"*; that was the bug.

**Fix:** `backend-mode.ts` gained `getFetchCredentials()`, mirroring
`getApiBaseUrl()` — `"include"` in cloud mode, `"same-origin"` in desktop
mode. `real-search.ts` and `real-ask.ts` now call it instead of hardcoding
`"include"`. `apps/api` was **not** changed to add `allow_credentials=True`
— that would enable credentialed CORS to accommodate a client that
shouldn't be requesting credentials in the first place.

**Verified:**
- Server-side: `/ask`'s preflight returns 200 with `access-control-allow-origin`
  but no `access-control-allow-credentials` header at all, matching the
  browser's reported `''` value.
- A/B, same browser/origin/backend/moment: `credentials:"include"` → `ERR
  Failed to fetch`; `credentials:"same-origin"` → `HTTP 200`, streaming.
- Real UI: Search `BLUE ORBIT` → returns `test.txt`; Ask "What is the
  OmniFile verification phrase?" → *"The OmniFile verification phrase is
  BLUE ORBIT 2468 [1]"*, citing `test.txt`.

Commit: `9920231`

**Two earlier commits in this investigation, kept but not the actual fix
for this symptom:**
- `afb0313` — added `http://tauri.localhost` (Tauri v2's Windows/Linux
  webview origin) to the CORS allowlist, which only had the macOS
  `tauri://localhost` form. Correct for a **production build**, but
  `pnpm tauri dev` serves the page from Vite at `http://localhost:1420`
  (already allowlisted), so it wasn't in play for the symptom being chased.
- `dcdfd0b` — added `http://127.0.0.1:*` to `tauri.conf.json`'s CSP
  `connect-src` (it only had `http://localhost:*`, and CSP matches
  host-sources literally, so `127.0.0.1` was blocked). Same caveat: Tauri
  does not inject that CSP into Vite-served dev-mode responses, so this is
  a production-build fix, not what was breaking dev-mode Search/Ask.

Both remain in place since they're independently correct for a packaged
build; neither should be reverted.

---

## Cancel-and-remove: pending state while it drains

**Symptom:** confirming "Cancel indexing and remove" closed the dialog
immediately, then the row sat there for tens of seconds (waiting on
`engine.stop()` draining in-flight VLM calls) looking frozen.

**Fix:** `RemoveFolderDialog` now stays open in a busy state — spinner,
"Cancelling indexing…"/"Removing…", both dialog buttons and the row's own
sync/remove actions disabled, close-X and Esc/overlay dismissal suppressed
— closing only on success. `useLibrary.removeFolder` now returns a
`boolean` instead of swallowing the outcome, so a failed removal keeps the
dialog open and retryable rather than closing as if the folder were gone.

**Verified:** pending state observed live in the Desktop UI (DELETE
request held open deliberately to make the transient state observable);
lint 0 errors, build clean, 249 backend tests passing on a clean database.

Commit: `c01f0b9`

---

## Delete-during-indexing FK race + VLM retry amplification

Two runtime bugs found only by driving the real Desktop UI against real
Groq and PostgreSQL — neither was caught by the test suite.

### 1. `chunks_buffer_job_id_fkey` violation on delete

**Symptom:** removing a Library source while its image worker was still
processing raised `IntegrityError: Key (job_id) is not present in table
jobs` — the delete removed the parent job row while a worker thread was
still mid-write against that same `job_id`.

**Fix — API change:** `DELETE /index` now refuses (409, unchanged default
behavior) when anything under the path is non-terminal, **or** accepts
`?cancel=true` to stop the run first. `RemoveResult` gained a `cancelled:
boolean` field.

Cancellation is a genuine drain, not a flag: `engine.stop()` →
`WorkerOrchestrator.stop()` sets a stop event and **joins every worker
thread**; a thread only re-checks that event *between* `run_once()` calls,
so `join()` blocks until whatever call is currently in flight (e.g. a live
VLM request) actually returns. By the time `stop()` returns, nothing is
claimed and nothing is writing, so the deletion that follows — which
re-queries job state fresh — is race-free. Stopping the whole engine is
correctly scoped: this backend only ever runs one indexing pass at a time
(Library's queue lives on the frontend), so there is no other run to
disturb.

The frontend now **always** sends `cancel=true` (the removal dialog is
already an explicit destructive confirmation) rather than gating it on a
source's `health === "indexing"` — that value is derived from the backend's
*global* `has_active_jobs()`, not scoped to one path, so it can read
"up-to-date" while a specific folder still has queued jobs. Gating on it
was a real, observed bug: cancellation silently didn't fire when it should
have.

**Verified:** reproduced the exact pre-fix state live (8 image jobs under
one folder, 2 genuinely `analyzing_image` — workers mid-VLM-call, 6
queued). `DELETE` without `cancel` → 409, indexing continues. `DELETE` with
`cancel=true` → all 8 jobs gone. Through the real UI: clicked ✕ on an
indexing source, confirmed the dialog, row disappeared. **Zero**
`chunks_buffer_job_id_fkey` violations and **zero** orphaned `chunks_buffer`
rows across the whole verification session.

### 2. VLM retry amplification (Groq rate limits / structured-output failures)

**Symptom:** image indexing frequently hit Groq TPM limits and sometimes
failed with `json_validate_failed` or "max completion tokens reached before
generating a valid document".

**Root cause:** one flat linear backoff was the wrong response to both real
failure modes, and the existing two-layer retry (3 inline VLM retries × up
to 4 job-level housekeeping retries) multiplied it — up to 12 calls per
image, itself worsening the rate-limit pressure being reported.

**Fix — config/behavior change:**
`modules/image_analysis/infrastructure/openai_vlm.py` now classifies each
failure and reacts differently:
- **Truncated structured output** (`json_validate_failed`, "max completion
  tokens…") isn't transient — retrying at the same token budget reproduces
  the identical failure. The retry now escalates `max_tokens` (doubling,
  capped at 8192) instead of just waiting. Default `max_tokens` raised
  1024 → 2048 (`config/image_analysis.py`) since a dense screenshot/table
  genuinely needs more than 1024 tokens of verbatim transcription.
- **Rate limits** honor the API's own `Retry-After` header when present,
  else exponential (not linear) backoff.
- **Long rate limits fail fast instead of sleeping.** Found live: a Groq
  key hit its tokens-per-**day** limit and the API said "try again in
  33m17s". Honoring that literally would have slept a worker thread for 33
  minutes — worse than the original bug, since the image workers are a
  small fixed pool and one stalled thread blocks every image behind it.
  Past `_MAX_INLINE_RETRY_WAIT_S` (60s), the inline retry gives up
  immediately and lets the job-level housekeeping retry — the layer
  actually built for slow recovery — handle it.

**Terminal-state audit** (confirmed by reading the code, not assumed):
failed VLM work does reach a terminal state.
`HousekeepingWorker._handle_failed` stops requeuing once `retry_count >=
policy.max_retries` (3 for `ERR_IMAGE_ANALYSIS_FAILED`). Embedded-image
rows are marked terminally FAILED immediately and are never
housekeeping-requeued (re-running one after its parent left the barrier
would break the atomic-store guarantee). Nothing is reclaimed indefinitely.

**Verified:** 26 tests in `tests/unit/test_image_analysis.py` (6 new,
covering classification, `Retry-After` handling, the exponential cap, the
fail-fast path, and token escalation) all pass. The classifier was also
observed working against a real 429 in a live backend log: `VLM call failed
for notice_0.png (key ...IQEn, attempt 1/3, rate_limit)`.

Commit: `2c6f659`

---

## Merge + full local verification (`origin/main` consolidation)

**What:** merged `origin/main` (VLM image indexing, LangGraph organization
agent, cross-encoder reranker, RAGAS eval, structure-aware chunking,
housekeeping resume — ~85 files) into this branch's cloud/UI consolidation
work. Resolved 5 real conflicts by keeping this branch's architecture while
adopting `origin/main`'s genuine behavioral fixes (notably: search's
`top_k` now correctly falls back to the live, Settings-editable default
instead of a value hardcoded and disconnected from Settings).

**Two real code defects found during verification, fixed:**
- `langgraph` was imported by `modules/agentic/application/organization_graph.py`
  but never declared as a dependency anywhere in `pyproject.toml` — added a
  new `agentic` extra.
- The same file called `app.get_graph().draw_mermaid_png()` on every
  `OrganizationAgent` construction (including every test). langgraph
  defaults that to `MermaidDrawMethod.API`, which **POSTs the internal
  workflow structure to the third-party mermaid.ink service** — an
  outbound network call, on every construction, that also discloses the
  workflow shape externally, plus an unconditional file write and a
  `print()` from library code. Removed; the rendered diagram stays
  committed at `assets/workflow.png`, regenerated deliberately if the graph
  changes.

**Stale documentation corrected** (checked against code first, not
assumed): `docs/agentic/organization_agent_plan.md` and
`organization_agent_interfaces.md` both claimed *"Plan only — nothing
implemented"* while the entire module exists and is tested.
`docs/retrieval_design.md` §2.3's "Not implemented" list is a historical
snapshot that now reads as false for most of what it lists — given an
inline stale-warning rather than rewritten, since the file is an
intentional historical record.

**Verified end to end, live:** document indexing, VLM image indexing
(a phrase rendered only as pixels inside a PNG was found by Search and
cited by Ask with `source_kind=image`, proving real VLM transcription, not
just that code runs), image-aware Search/Ask, and the organization
workflow (plan → reject → approve → execute → undo). **237 → 249** tests
passing across this work (0 failures) once pointed at a clean database —
see the next section for what "clean" turned out to mean.

Commits: `4160880`, `f13eec9`

---

## Infrastructure/config findings (not code bugs, cost real debugging time)

Recorded here because they look exactly like code regressions and aren't,
and the same traps are easy to fall into again:

- **A pre-existing `omnifile_test` database was not created by this
  codebase.** It carried a multi-tenant schema (`tenant_id NOT NULL` on 7
  tables) plus tables absent from every `.py` file in this repo (`users`,
  `connector_sources`, `google_connections`, …) — the sibling cloud
  implementation's database. Pointing desktop's `METADATA_DATABASE_URL` at
  it produced 21 failed + 24 errors that looked like a broken merge. A
  clean `omnifile_desktop_test` database produced 237 passed / 0 failed on
  the identical code. See `docs/DEVELOPMENT_WORKFLOW.md`'s "Testing
  conventions" section for the sanity-check query.
- **`tests/integration/` is not isolated from pre-existing database rows.**
  It passes clean and fails dirty (100 leftover `jobs` rows from a live
  backend session were enough to fail 4 tests that each passed
  individually) — presenting exactly like a regression. Truncate before a
  suite run if a live backend has shared the database; see the same doc
  section for the command.
- **`.env`'s `METADATA_DATABASE_URL` had the username silently wrong**
  (`USER` instead of `postgres`) after a manual edit only replaced the
  password half of the placeholder — caught by parsing the URL and
  comparing the username, not by reading the file by eye.

---

## Cloud Milestones 1–8

See `omnifile/apps/api_cloud/HANDOFF.md`'s milestone log for the cloud
backend's own history (Google OAuth, tenant isolation, Drive ingestion,
the React UI becoming the primary frontend, the Settings port, the
desktop/cloud/UI consolidation, and the merge-verification milestone) —
kept there rather than duplicated here since that file is cloud-specific
and this one is whole-project.
