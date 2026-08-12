# Misinformation (OWASP LLM07)

Desktop, in shared `modules/` so cloud inherits it. Status: implemented,
tested, verified against a real model. Not committed — see
[`HANDOFF.md`](HANDOFF.md).

## 1. The real problem

A RAG system's characteristic failure is not a wrong retrieval, it is a
*confident* answer built on nothing. Three shapes matter here, and they are
distinct:

1. **Answering with no evidence.** Retrieval returns nothing useful and the
   model falls back on what it remembers about the world.
2. **Fabricated provenance.** The answer carries `[99]` — a passage number
   that was never retrieved. This is the worst of the three, because the
   citation is precisely the thing a careful reader uses to decide whether to
   trust the claim, and a fabricated one converts scepticism into misplaced
   confidence.
3. **Silently picking a side.** The corpus holds two versions of the same
   contract; retrieval returns both; the model states one figure as *the*
   answer. The user never learns a second version existed.

## 2. What was already there

Genuinely solid, and worth stating so nobody rebuilds it:

- **Empty retrieval already refused, without calling the LLM.**
  `AnswerService._prepare` returns a refusal when `search()` comes back empty,
  so shape (1) above was closed for the no-results case, at zero token cost.
- **The relevance gate** ([`RETRIEVAL_RELEVANCE.md`](RETRIEVAL_RELEVANCE.md))
  already stopped Ask being handed four unrelated PDFs, which is what turns a
  thin retrieval into a confident wrong answer.
- **The prompt already asked** for citations and for admitting ignorance.
- **Invented markers were already dropped** from the `citations` list.

## 3. What was actually missing

The gap was that all of the above except the empty-retrieval refusal was
**advisory**. Concretely, before this work:

- An answer that cited **nothing at all** was served as a normal, finished
  answer. `test_answer_with_no_markers_yields_no_citations` asserted exactly
  that — the vulnerable behaviour was pinned by a passing test.
- An answer citing `[99]` had the marker dropped from `citations` but **left
  in the answer text**. The user read "revenue tripled [99]" with a citation
  panel that simply did not mention it. Dropping it from a list the reader may
  never expand is not a defence; the fabricated provenance claim still shipped.
- **Nothing detected contradictions.** Two retrieved passages saying 30 and 60
  days produced whichever one the model preferred, with no signal at all.

Or, in the framing the rest of this work uses: the prompt asked, and nothing
checked.

## 4. What was fixed

Two new pure domain modules, both dependency-free and shared by both backends.

**[`domain/grounding.py`](../../omnifile/modules/generation/domain/grounding.py)
— citation integrity.** `assess(text, valid_markers)` compares the `[n]`
markers in the answer against the marker set the `ContextBuilder` actually
issued, which is derived from retrieval alone and cannot be influenced by the
model. Three verdicts: `OK`, `FABRICATED_MARKER`, `UNCITED`.

A fabricated marker is reported **even when valid markers are also present**.
"Revenue rose [1] to $4M [99]" is not two-thirds grounded — the invented half
is exactly the claim nobody can check, and letting a real citation elsewhere
excuse it is how one bad figure rides along inside a sound-looking answer.

**[`domain/conflict.py`](../../omnifile/modules/generation/domain/conflict.py)
— disagreement detection.** Deliberately narrow: *numeric* disagreement about
a *shared subject*, and nothing else. Two figures conflict when they are the
same kind of quantity (currency, percentage, duration, scaled), differ in
value, and sit inside enough shared wording to be plainly about the same
thing. It compares across passages only — one document listing several figures
is an ordinary price list, not a contradiction.

It is tuned for **precision over recall**. A false "sources disagree" warning
on a correct answer teaches users to ignore warnings, and an ignored warning
protects nobody. It will miss real conflicts — prose contradictions ("the deal
closed" vs "fell through") are not detected at all — and that is the intended
trade, not an oversight.

**One bounded repair, then fail closed** (`AnswerService._grounded_text`). On a
failed verdict the original messages are re-sent with the failed answer and a
correction that *names the specific failure* and restates the legal marker set.
Exactly one retry: the failure being corrected is a model disregarding an
instruction it already had, and a model that ignores a specific named
correction will not be talked round by a third ask — each attempt is another
paid call and more latency. If the retry also fails, the answer is replaced by
a refusal (`finish_reason="ungrounded"`).

Two details that are load-bearing:

- **The repair directive explicitly permits refusing.** Without that, the retry
  becomes pressure to attach *some* citation to an unsupported claim — turning
  a detectable failure into an undetectable one.
- **A model's own refusal is passed straight through**, never repaired. An
  honest "I don't know" has no citations by nature; validating it as `UNCITED`
  and demanding citations would be precisely backwards. Matched by substring,
  since models reword and append.

**Both sides of a conflict get cited.** When the finder detects a conflict and
the model cited only one side, the counterpart is added to `citations`. A
warning saying "passages 1 and 2 disagree" is not actionable if passage 2 has
no row to open. The addition is driven purely by the deterministic finder,
never by anything the model claimed.

**Streaming keeps the same guarantees.** Validation needs the complete text, so
the stream is served optimistically and judged at the end. Not a hole: the
final `Answer` replaces what was streamed (`apps/ui`'s `finalizeTurn` assigns
`text: answer.text`), so a repaired or refused answer overwrites the
provisional one on screen. Verified in the browser, not just asserted.

**The prompt was extended too** — asking the model to surface disagreement and
cite both sides, and to cite only passage numbers that exist. That is the
advisory half; the warning above fires whether or not the model complies.

## 5. Key files

| File | Change |
|---|---|
| `modules/generation/domain/grounding.py` | new — verdicts, repair directive, refusal text |
| `modules/generation/domain/conflict.py` | new — numeric disagreement finder |
| `modules/generation/application/answer_service.py` | validate → one repair → fail closed; conflict warnings; cite both sides |
| `modules/generation/application/prompt_builder.py` | ask for real markers only; surface disagreement |
| `modules/generation/application/factory.py` | `enforce_grounding`, tied to the injection demo's switch |
| `apps/ui/src/lib/api/types.ts` | `ungrounded` finish reason + `isRefusal()` |
| `apps/ui/src/features/ask/components/AskEntry.tsx` | refusals render alike (muted, Search fallback) |
| `tests/unit/test_misinformation.py` | new — 34 tests |
| `tests/unit/test_generation.py` | one test updated: it pinned the old vulnerable behaviour |

`enforce_grounding` is a **separate switch from `hardened`** because they
defend different things (who the model obeys vs. whether output is tied to
evidence). The factory turns it off alongside the injection demo only so that
demo keeps reproducing the exact pre-hardening behaviour it claims to show.

## 6. Tests and verification

[`tests/unit/test_misinformation.py`](../../tests/unit/test_misinformation.py)
— 34 tests, no network, covering the five required scenarios plus the
domain functions in isolation, the streaming path, and the demo escape hatch.
Self-contained fakes: it deliberately does not import from `test_generation`,
because that cross-module pattern does not resolve in this repo (see §7).

**Live verification against the real configured provider** (Groq; Postgres was
down, so search/metadata were faked and the *LLM was real* — that is the half
scripted tests cannot cover, since the open question is whether a real model
actually obeys the repair directive):

```
1. unknown fact (nothing retrieved) -> no_context, 0 LLM calls
2. supported fact                   -> "…BM25 … fused with dense … via RRF [1]", cites retrieval.md
3. forced "[99]"                    -> repaired to a valid [1] answer, 2 LLM calls
4. forced uncited answer            -> repaired to a valid [1] answer, 2 LLM calls
5. 30 days vs 60 days               -> model surfaced both AND cited [1][2];
                                       warning: 'Passages 1 and 2 disagree about
                                       "acme due invoice payment terms" (30 days vs 60 days)'
```

The repair path works on a real model, not just a scripted one — cases 3 and 4
each converged in exactly one retry.

**Live verification in the desktop UI** (`pnpm dev`, backend stubbed at the
network boundary to emit the two new response shapes):

- An `ungrounded` refusal renders muted (`color: var(--muted-foreground)`)
  with the "Search documents →" fallback — identical to `no_context`, rather
  than looking like a confident answer.
- A conflict renders its warning above the answer, with
  "Evidence-based sources (2)" — both sides citable.

**Regression:** 401 unit tests pass. The 2 `test_retrieval` failures are the
pre-existing ones documented in `CLAUDE.md`. UI: 28 tests, `tsc -b` and
`eslint` clean.

## 7. Remaining trade-offs / honest limits

- **This checks provenance, not truth.** An answer that cites a real passage
  and misrepresents what it says passes every check here. Verifying the claim
  against the passage is claim-by-claim verification, explicitly out of scope,
  and would need a second model call per claim.
- **Conflict detection is numeric only, and conservative.** Prose
  contradictions are invisible to it. Tuned to under-report; the constants
  (`_MIN_SHARED_WORDS = 2`, the context window) are judgement calls from a
  small sample, and like the relevance gate's thresholds they are the first
  thing to revisit if users report noise.
- **"Cite both" can attach a citation the model never made.** Deliberate and
  deterministic, but it means `citations` is no longer strictly "what the model
  cited" — it is "what the reader needs to check this answer". The warning
  next to it explains why the extra row is there.
- **The repair costs a second model call** on every failed validation —
  latency and tokens on exactly the answers that were already slow. One retry
  is the cap partly for that reason.
- **A mid-stream reader sees the unvalidated text.** The final answer replaces
  it, but someone watching closely will have seen `[99]` before it was
  repaired. Fixing that properly means withholding the stream until validation,
  which trades away the streaming UX entirely; not done.
- **`_is_refusal` is substring matching.** A model that refuses in genuinely
  different words ("the documents don't cover this") is treated as an uncited
  answer and sent for one pointless repair. It fails safe — the outcome is
  still a refusal — but it costs a call.
- **Cloud inherits the code, not the verification.** The changes are in shared
  `modules/`, so `apps/api_cloud` gets them through the same `AnswerService`
  and already forwards `warnings`/`finishReason`. No live run was done against
  cloud — the same caveat `HANDOFF.md` §4c records for the rest of this work.
- **Pre-existing, unrelated:** `tests/unit/test_storage_worker_chunks.py` does
  not collect in this environment (`from tests.unit.test_retrieval import …`
  needs `tests` importable as a package, and there is no `__init__.py`). Not
  caused by this work; noted because it makes a full-suite run look broken.
