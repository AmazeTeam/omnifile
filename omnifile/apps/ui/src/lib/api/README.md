# `lib/api` — the backend boundary

`apps/api` (the FastAPI backend) has exactly one real route so far —
`GET /search` (`apps/api/routes/search.py`). Every other route is still a
one-line stub. This folder exists so feature code can be built against a
stable, typed interface, with each method pointed at the real thing
independently as its own endpoint lands — no rewrite required either way.

## Files

| File             | What it is                                                                                                                                                                                                                                     |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `types.ts`       | Provisional response shapes. Marked per-type as `REAL SHAPE` (mirrors an actual dataclass in `omnifile/modules/shared/schemas.py`) or `INFERRED` (no backend concept exists yet; shaped from the product requirement only).                    |
| `client.ts`      | `OmniFileApiClient` — the interface feature code depends on. Deliberately excludes pause/resume and on-demand reindex: no backend capability backs them (see `docs/ENGINEERING_TASKS.md`).                                                     |
| `fixtures.ts`    | Realistic sample data for every state a screen needs to design against: empty library, indexing in progress/done/failed, search results/no results, a streamed answer with citations, a no-context refusal, backend unavailable.               |
| `mock-client.ts` | `createMockClient()` — implements `OmniFileApiClient` from fixtures, with an artificial delay so loading states are exercisable. Accepts per-method overrides — the seam a real method plugs into before its whole client is worth generating. |
| `real-search.ts` | The one real method today: calls `GET /search` on `apps/api` directly. Hand-written, not generated — not worth an OpenAPI toolchain for a single route yet.                                                                                    |
| `index.ts`       | Exports `apiClient`, the single instance feature code should import: `createMockClient({ search: realSearch })`. `search` is real; everything else is still fixture-backed until its own endpoint exists.                                      |

`search.py` joins against `MetadataDB` server-side and returns `path` (and
`modifiedAt`/`indexedAt` where available) on every result — the frontend no
longer guesses at this shape or does a second per-result lookup. The
`INFERRED` marker on those three fields in `types.ts` is now historical
context, not a live caveat.

## The rule

Feature code imports `OmniFileApiClient` (the type) and `apiClient` (the
instance) from `lib/api`. It never imports `mock-client.ts` or `fixtures.ts`
directly, and it never hand-writes a `fetch()` call or a guessed response
shape inline. That's what makes the swap below a one-line change instead of
a rewrite.

## Swapping in the next real route

`search` swapped in as a hand-written `fetch()` behind `mock-client.ts`'s
override seam — not worth an OpenAPI toolchain for one route. Once several
routes are real, revisit that call:

1. Get `apps/api`'s OpenAPI schema (FastAPI generates this automatically).
2. Generate a typed client with `openapi-typescript` or `orval`.
3. Implement `OmniFileApiClient` on top of the generated client (or replace
   the interface with the generated one directly, if its shapes are close
   enough).
4. Change the line in `index.ts` that constructs `apiClient` to use it.
5. Delete `types.ts`'s hand-written shapes once the generated ones cover
   them — don't maintain both. Delete `real-search.ts` at the same time.

Until each method's endpoint is real, treat its shape in `types.ts` as a
hypothesis, not a contract.
