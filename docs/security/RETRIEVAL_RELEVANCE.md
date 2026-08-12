# Retrieval Relevance Gate

Desktop first, fix lives in shared `modules/`. Status: implemented, tested,
verified end to end through the real API. UNCOMMITTED -- working tree only.

## 1. The real problem

Observed in the running UI. Question: *"What is the employee security code?"*
The answer came from `vector_demo.txt`, but Ask also received four unrelated
passages — two pages of an ITI graduation-projects PDF, an ML lecture PDF, and
`Leakage.txt` — and the model spent most of its answer explaining that
`[1] [2] [3] [5]` were irrelevant.

`top_k` was behaving as a quota rather than a maximum. Every unrelated document
in the corpus got a free seat in the context window: wasted tokens, and one
extra attacker-controlled passage per irrelevant document for no retrieval
benefit. It is the prompt-injection surface widening itself in proportion to
corpus size.

## 2. What was found

**The reranker existed but was switched off.** `RetrievalConfig.use_reranker`
defaults to `False` and only the *benchmark* routes ever set it — `apps/api`
built a plain `RetrievalConfig()`. So Ask's final ordering was raw RRF fusion,
which has no notion of "irrelevant", only of "ranked lower". Given five
candidates it returns five, whatever they are.

**The percentages were relative, not calibrated.** The UI computed
`Math.round((c.score / maxScore) * 100)` — each citation's RRF score over the
best score *in that same answer*. That makes the top hit 100% **by
definition**, which is exactly what was seen: an unrelated PDF at 100%, 91%,
88%, and the document that actually answered the question at 53%. The figure
measured position within one result set, not relevance to the question, while
being presented as a match percentage.

A note on why the obvious fix is wrong: thresholding the RRF or cosine score
would not have helped. Those scores are relative — the best of five irrelevant
passages still scores highest — so any cutoff is a rank cutoff wearing a
different hat.

## 3. What was fixed

**Reranker enabled for the desktop app** (`apps/api/main.py`), left off in
`RetrievalConfig`'s own default so benchmarks keep controlling it explicitly
and offline test runs don't start downloading a model.
`OMNIFILE_DISABLE_RERANKER=1` restores the previous behaviour on a machine that
cannot fetch it.

**Relevance gate** — `HybridSearchService._gate`, applied to reranked results
and only when the caller opts in (`Query.apply_relevance_gate`; Ask sets it,
Search does not — see §5b). A cross-encoder scores each `(query, passage)`
pair independently, so its output means something on its own rather than
describing a position in a list. Two rules: a permissive floor
(`min_relevance`) plus a relative margin (`relevance_margin`) below the best
passage. `rank` is renumbered contiguously so filtered output does not read
`[1] [3] [4]`.

Flow is now `dense + BM25 → RRF → rerank → relevance gate → LLM`.

**`top_k` is a maximum.** One relevant passage returns one. Nothing relevant
returns **empty**, and `AnswerService` already refuses on an empty result set —
no LLM call, no tokens, and a refusal that a persuasive passage cannot argue
its way out of. Passing the least-bad passage instead would have made refusal
depend on the model choosing to refuse, which is the weaker guarantee this gate
replaces.

**The percentage now measures relevance.** `Citation.relevance` carries
`sigmoid(cross-encoder score)` in `0..1`, set only when a reranker actually
judged the pair (detected via `retrieval_score`, which only the reranker
populates) and `null` otherwise — in which case the UI shows no badge rather
than a number nothing measured. Logistic squashing suits a ms-marco
cross-encoder's binary relevance objective, and puts `sigmoid(0) = 50%` exactly
on the threshold the gate applies, so the number a user reads lines up with the
decision the system made.

## 4. Key files

| File | Change |
|---|---|
| `modules/retrieval/application/search_services.py` | `_gate()` (new); applied after both rerank call sites |
| `config/retrieval.py` | `min_relevance`, `relevance_margin` |
| `modules/shared/schemas.py` | `Query.apply_relevance_gate` (Ask opts in) |
| `apps/api/main.py` | reranker on by default, `OMNIFILE_DISABLE_RERANKER` escape hatch |
| `modules/generation/application/answer_service.py` | `_relevance_of()` (new); `Citation.relevance` populated |
| `modules/shared/schemas.py` | `Citation.relevance` |
| `apps/api/routes/ask.py`, `apps/api_cloud/routes/ask.py` | `relevance` on the wire |
| `apps/ui/.../AskEntry.tsx`, `lib/api/types.ts` | badge reads `relevance`; `score` documented as not displayable |

The gate is in shared `modules/`, so cloud inherits it once its config enables
a reranker.

## 5. Tests and verification

`tests/unit/test_relevance_gate.py` — 14 tests: only relevant passages
returned; multiple genuinely-relevant passages all survive (the gate must not
collapse every query to one result); empty on nothing relevant; contiguous
rank; keyword queries survive despite scoring below zero; Search is never
gated; the margin adapts to the query; `top_k` still caps; no reranker means
no gating; and `relevance` is `None` for an unreranked result.

**Against the real corpus, real cross-encoder, real database** — the exact
adversarial set (`vector_demo.txt`, unrelated ITI/ML PDFs, `Leakage.txt`):

```
"What is the employee security code?"

BEFORE (RRF only)                          AFTER (rerank + gate)
[1] vector_demo.txt          rrf=0.0328    [1] vector_demo.txt   ce=+7.68  (100%)
[2] ITI graduation…pdf       rrf=0.0304    -> 1 passage reaches the LLM
[3] ITI graduation…pdf       rrf=0.0275
[4] L03_04 ML1…pdf           rrf=0.0267
[5] Leakage.txt              rrf=0.0161
```

Other required cases, same corpus:

| Query | Result |
|---|---|
| `NEW-4827` (rare exact identifier) | `vector_demo.txt`, `ce=+8.77` — BM25 recall intact, strongest score of any query |
| "graduation project ideas for students" | 2 passages kept |
| "machine learning course topics and lectures" | 4 passages kept |
| "melting point of tungsten in kelvin" | **0 kept** → deterministic refusal, no LLM call |

**Through the real API** (`POST /ask`, backend running with the reranker):

> "The employee security code is NEW-4827 [1]."

One citation, `vector_demo.txt`, `relevance = 0.9995`. The unrelated PDFs and
`Leakage.txt` never reached the prompt, and the answer no longer narrates which
passages were irrelevant — because none were sent.

374 unit tests pass. The 2 `test_retrieval` failures are pre-existing and
documented in `CLAUDE.md`.

## 5b. The first version was too strict — what that taught

Shipped to the real UI, the initial gate broke ordinary use: typing `security`
into Ask returned nothing at all. Two mistakes, both found by using the app
rather than by testing it.

**A single absolute threshold assumed question-shaped queries.** The
cross-encoder is trained on *question → passage* pairs, so a bare keyword
scores far lower than the same intent phrased as a question — measured on this
corpus, the correct document scored **-1.70** for `"security"` and **+9.43**
for `"employee security code"`. The *ranking* was right in both cases; only the
absolute number moved. A floor at `0.0` therefore discarded correct results for
anyone who types keywords instead of sentences.

**The gate was applied to Search as well as Ask.** That was simply wrong.
Search is keyword browsing — someone typing a word wants to see what matches,
and an irrelevant row costs them nothing. Ask is where an irrelevant passage
costs tokens and hands an injected document a seat in the context window.

Fixed by making the gate **opt-in** (`Query.apply_relevance_gate`, set by
`AnswerService` only) and replacing the single threshold with two rules:

- a permissive **floor** (`min_relevance = -4.0`) that only catches passages
  unrelated to anything, and
- a **relative margin** (`relevance_margin = 6.0`) dropping anything that far
  below the best passage.

Neither works alone. A floor tuned for questions discards correct keyword
results; a margin alone keeps five equally-irrelevant passages whenever nothing
good exists. Together they adapt to how the query was phrased instead of
assuming a fixed scale.

Re-verified across both surfaces on the real corpus:

| Query | Ask (gated) | Search |
|---|---|---|
| `security` | 1 → `vector_demo.txt` | 5 results |
| `security code` | 1 → `vector_demo.txt` | 5 results |
| `What is the employee security code?` | 1 → `vector_demo.txt` | 5 results |
| `NEW-4827` | 1 → `vector_demo.txt` | 5 results |
| `winning team` | 1 → `winning team.docx` | 5 results |
| `machine learning` | 5 kept | 5 results |
| `melting point of tungsten in kelvin` | 0 → refuses | 5 results |

## 5c. Search's own percentage, and the "matches" count

Enabling the reranker changed what `SearchResult.score` *means* for Search too
— from an RRF value to a cross-encoder logit — and Search had its own copy of
the same relative-normalisation bug. With logits it produced **`-300%`,
`-309%`, `-312%`**, and no badge at all whenever every score was negative
(`maxScore > 0` was false). Same root cause as Ask's "100%", different surface.

Fixed by giving Search the same calibrated `relevance` value, computed once in
`modules/retrieval/domain/relevance.py` so the two surfaces cannot drift apart
again. `relevance_of()` is now the single definition of what may be shown;
`score` is documented as not displayable on both the Python and TypeScript
sides.

Verified against the real API for `hangman`:

| Result | score | badge |
|---|---|---|
| `PythonDay02.pdf` (contains "hangman") | `+3.36` | **97%** |
| `PythonDay03.pdf` | `-10.06` | 0% |
| `Emotion-Aware Chatbot…` | `-10.39` | 0% |
| `L1 & L2 - ML 1…` | `-10.48` | 0% |

**The "1 match" count was also wrong** — and predates this work. It was
`group.chunks.length`, the number of *retrieved passages* from that file, never
occurrences of the typed term. That is why `PythonDay03.pdf`, whose snippet
reads "Thank You", displayed "1 match" for `hangman`: it was retrieved on
semantic similarity and contains the word nowhere. Relabelled to
"N passage(s)", which is what the number actually counts. Counting real term
occurrences would be a different feature; claiming to already do it was the bug.

## 6. Remaining trade-offs

- **A second model now loads at startup** (`ms-marco-MiniLM-L-6-v2`, ~90 MB)
  and every Ask pays cross-encoder latency over up to `rerank_candidates` (50)
  passages. On CPU that is real, if modest. `OMNIFILE_DISABLE_RERANKER=1` exits
  to the old behaviour, at the cost of losing the gate with it.
- **The floor and margin are empirical, not derived.** `-4.0` and `6.0` were
  chosen from measured scores on this corpus after the first version proved
  too strict in real use. They are configurable because the right values
  depend on the corpus and on how users phrase queries; a very different
  corpus may need retuning, and there is no principled way to pick them
  without measuring.
- **Search shows 0% rows.** Unfiltered by design (recall matters there), so a
  query with one good hit still lists four passages at 0%. Honest, but it
  invites "why is this here?" -- hiding them would be filtering Search,
  which is what §5b just undid.
- **Search is deliberately unfiltered**, so it can still show weak matches.
  That is the intended split (recall in Search, precision in Ask) but it
  means the two surfaces can disagree about the same query, which may read
  as inconsistent.
- **Refusing is now easier than it was.** Retrieval returning nothing produces
  a flat "I don't know based on the indexed documents." That is correct when
  the corpus genuinely lacks the answer and annoying when the gate was wrong —
  and the user cannot tell those apart from the message.
- **Without a reranker there is no gate at all.** A machine that cannot fetch
  the model silently keeps the old fill-to-`top_k` behaviour. The fallback is
  deliberate (guessing from RRF would be worse) but it is a silent difference
  in behaviour between two installs.
- **Cloud gets the mechanism, not the setting.** The gate lives in shared
  `modules/`, but cloud's config does not enable a reranker, so nothing changes
  there until it does.
- **The relevance figure is calibrated, not certified.** `sigmoid(logit)` is a
  reasonable reading of a cross-encoder trained on a binary objective; it is
  not a probability anyone has validated against human judgements on this
  corpus. It is honest about *what* it measures, which the previous number was
  not.
