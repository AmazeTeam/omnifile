# Engineering tasks this scaffold intentionally left open

Things the frontend assumes, stubs around, or leaves a placeholder for.
Each is real work, not a TODO comment — tracked here instead of buried in
code so they don't get lost or accidentally "finished" by a UI change
that happens to paper over them.

---

## 1. Python/FastAPI sidecar packaging

The desktop app needs the FastAPI backend (`omnifile/apps/api`, itself
still unbuilt — see the earlier codebase audit) bundled as a standalone
binary Tauri can spawn as a sidecar. Nothing here builds that binary.

**Next step:** package `apps/api` with PyInstaller (or similar) into a
single executable per target OS, then wire it into `src-tauri/tauri.conf.json`
under `bundle.externalBin`. This is backend/build tooling work, independent
of anything in `src/`.

## 2. Tauri capability permissions

`src-tauri/capabilities/default.json` currently grants `core:default` plus
the specific dialog/opener permissions the platform adapter
(`src/lib/platform/tauri.ts`) uses today (`dialog:allow-open`,
`opener:allow-open-path`, `opener:allow-reveal-item-in-dir`). Every new
native capability (filesystem scopes for indexing, notifications, etc.)
needs an explicit grant here — Tauri v2 denies by default.

**Next step:** as each new platform-adapter method is implemented, add its
exact permission (not a broad wildcard) here, and note in the PR why it's
needed.

## 3. Windows code signing

`tauri.conf.json`'s `identifier` (`com.omnifile.desktop`) is a placeholder.
An unsigned installer trips Windows SmartScreen — a real trust problem for
the government/enterprise buyer this product targets. Getting a
code-signing certificate has lead time.

**Next step:** finalize the real reverse-domain identifier (changing it
later affects update identity), and raise cert procurement with whoever
owns legal/procurement early — before it blocks a release.

## 4. Updater strategy

No auto-update mechanism is wired in. Tauri has an official updater
plugin, but shipping it after customers already have unversioned installs
is more painful than including it from the start.

**Next step:** decide before v1 ships, not after.

## 5. OpenAPI client generation

`src/lib/api/` is hand-typed against best-effort guesses (see its
`README.md` for exactly which types are real vs. inferred). This is
explicitly temporary.

**Next step:** once `apps/api` exists and exposes its OpenAPI schema,
generate a typed client (`openapi-typescript` or `orval`), implement
`OmniFileApiClient` on top of it, and change the one line in
`lib/api/index.ts` that constructs `apiClient`. Delete the hand-written
types in `lib/api/types.ts` once the generated ones cover them.

## 6. API startup and health-check lifecycle

`useBackendHealth()` (`src/lib/api/use-backend-health.ts`) assumes a
`getBackendHealth()` call just... works. In reality the sidecar takes time
to start, might fail to start, and the frontend has no defined way to know
when it's ready versus still booting versus dead.

**Next step:** design a real startup/health-check protocol (e.g. the
frontend polls a `/health` endpoint with backoff until the sidecar
responds, with a visible "starting up" state distinct from "unavailable").
`BackendHealth` in `lib/api/types.ts` will need fields for this.

## 7. Sidecar failure and recovery behavior

Related to #6 but distinct: what happens if the sidecar crashes _after_ a
successful start? Nothing in this scaffold defines a restart policy, a
user-facing "the backend crashed" state, or whether in-flight operations
(an indexing run, a streaming Ask answer) can recover or just fail.

**Next step:** this is as much a backend/process-management decision as a
frontend one — the Rust shell likely needs to own restart logic, and the
frontend needs a corresponding state to render.

## 8. Desktop/web capability differences

`src/lib/platform/web.ts` refuses every method with `NotSupportedError`
rather than guessing at a Google Drive / File System Access API
integration. That's deliberate — no web/Drive deployment is committed to
yet (see the framework-decision discussion this scaffold follows from).

**Next step:** if/when a web deployment becomes a real commitment, this is
the one file that changes. Expect it to need real backend support too
(indexing "a folder" stops meaning `os.walk` and starts meaning paging
through the Drive API) — that's backend work, not something the frontend
adapter alone can solve.

## 9. `SearchResult` is missing fields the UI needs to render a result at all — RESOLVED

Discovered while implementing Search. The backend's `SearchResult`
dataclass (`omnifile/modules/shared/schemas.py`) has no `path` field —
the Streamlit prototype resolves a result's filename with a _second_,
per-result lookup against `MetadataDB`.

**Resolved**: `apps/api/routes/search.py` joins against `MetadataDB`
server-side (same pattern `AnswerService._path_for` uses for citations) and
returns `path`, `modifiedAt` (`MetadataRecord.basic.last_modified`), and
`indexedAt` (`MetadataRecord.created_at`, the closest real proxy — no
dedicated "indexed at" field exists) on every result. A result with no
resolvable metadata record is dropped rather than sent unnamed. `lib/api/types.ts`
and this repo's `SearchResult.path`/`modifiedAt`/`indexedAt` comments are
updated accordingly.

## 10. `apps/api`'s remaining stub and mock-backed surface — RESOLVED (health)

`routes/indexing.py` is real (`POST/GET/DELETE /index`), alongside
`GET /search` and `POST /ask`. `websocket/status.py` remains a one-line
placeholder — untouched, out of scope.

**Resolved**: `getBackendHealth` now calls the real `GET /health`
(`lib/api/real-health.ts`) the same way `search`/`ask`/`indexing` were each
swapped in — stopping the real backend now visibly changes the nav rail
and every screen's backend-unavailable state. `listSources`/`indexFolder`
stay mock-backed and unused by Library on purpose (Source is frontend-only,
see the Library UX & IA doc) — not a gap, a confirmed decision.

## 11. Library never surfaces real per-file indexing failures — RESOLVED

**Resolved**: `GET /index/status` now returns `failedFiles` (real
`file_path`/`error_code`/`error_msg` per failed job, sourced from
`JobsBuffer.list_by_status("failed")`, promoted onto `IJobQueue`). The
frontend attributes failures to a source by path prefix (same pattern as
everything else Source-shaped) and shows both the failed count and an
expandable per-file list with real reasons (`LibrarySourceRow.tsx`). A
source with partial failures stays `"up-to-date"` for its successful files
rather than being marked wholesale `"failed"` — a folder that mostly
worked is still a usable source.

## 12. Removing a folder has no confirmation step — RESOLVED

**Resolved**: `RemoveFolderDialog.tsx`, a real confirmation step naming
what does and doesn't happen (original files untouched; indexed content
disappears from Search/Ask). Remove no longer deletes on a single click.

## 13. Removing a folder leaves orphaned vectors — RESOLVED

Was previously (wrongly) written up as blocked on `IVectorStore` having no
delete method — it doesn't need one, `remove(ids)` already existed.
**Resolved**: `remove_folder` now calls `chunk_store.get_vector_ids_by_job`
and `vector_store.remove(...)` before the metadata/chunk/job deletes it
already did. Verified live: 6 vectors → 3 after removing a 3-file folder,
exact match. `app.state.vector_store` added to `main.py`'s lifespan,
resolving its dimension from the existing `vectors` table's column type
where possible (cheap) rather than reloading the embedding model a second
time, falling back to a probe only for a never-indexed database.

## 14. The Library queue does not survive a backend outage gracefully

Verified live: if `apps/api` goes down while a source is indexing with
others queued behind it, every queued source cascades to `"failed"` within
one poll interval (~1.5s) of each other, rather than pausing and waiting.
Deliberately left as a follow-up, not fixed in this pass. **Preferred
direction for whoever picks this up**: a connection-level failure while
items remain queued should revert them to `"queued"` (not `"failed"`) and
retry once `GET /health` reports reachable again — today's fail-fast
requires the user to manually hit Sync on every affected source once the
backend returns.

**Next step:** each becomes real independently as its own endpoint is
built, following the same pattern `search` just did — no big-bang swap
required or expected.
