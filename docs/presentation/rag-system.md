# The RAG System

**A briefing document.** Section 1 is for everyone. Sections 2–4 are the
engineering detail. Section 5 is the honest list of limits, and Section 6 is
the questions you should expect, with answers.

Every number and model name here is taken from the code, not from memory.
Source references are given so any claim can be checked live.

---

## 1. What it is, in plain language

Someone in the company has a folder of documents — lectures, contracts,
invoices, research papers, slide decks. They want to ask a question in normal
language and get a real answer, not a list of ten filenames to open one by one.

The obvious approach is to hand everything to ChatGPT and ask. That fails for
three reasons, and understanding them is understanding why this system exists:

1. **The documents don't fit.** A language model can only read so much at once.
   A few hundred pages exceeds that budget.
2. **The model will make things up.** Asked something its documents don't
   cover, a model answers from general knowledge — confidently and sometimes
   wrongly. In a business setting that is worse than no answer.
3. **You can't check the answer.** Without a pointer to the source, nobody can
   verify a claim, and nobody should act on it.

**RAG — Retrieval-Augmented Generation — solves all three.** Instead of giving
the model everything, we *retrieve* only the handful of passages relevant to
the question, and require the model to answer **only** from those passages and
**cite** each one.

> The one-sentence version for the CEO: *the model is not allowed to answer
> from what it thinks it knows — only from your documents, and it has to show
> you where each statement came from.*

The result: an answer in seconds, grounded in the company's own material, with
a clickable citation that opens the exact page with the exact sentence
highlighted.

### What you actually see

```mermaid
flowchart LR
    Q["You ask:<br/>What is collaborative filtering?"] --> S[System finds the<br/>4 most relevant passages]
    S --> L[Model writes an answer<br/>using only those passages]
    L --> A["Answer with 1 2 3 markers"]
    A --> C["Click a marker -> the source page opens,<br/>passage highlighted"]
```

---

## 2. How it works: the two halves

Every RAG system has two halves that run at completely different times.

```mermaid
flowchart TB
    subgraph ING["INDEXING — runs once per document, in the background"]
        F[Document on disk] --> E[Extract text<br/>page by page]
        E --> IM[Analyse embedded<br/>images with a vision model]
        E --> CH[Split into overlapping chunks]
        IM --> CH
        CH --> EM[Convert each chunk<br/>into a vector]
        EM --> ST[(PostgreSQL:<br/>text + vectors + metadata)]
    end

    subgraph ANS["ANSWERING — runs per question, in about a second"]
        QU[Question] --> DR[Dense search<br/>by meaning]
        QU --> SR[Sparse search<br/>by exact words]
        DR --> FU[Fuse the two rankings]
        SR --> FU
        FU --> CB[Pack into the<br/>context budget]
        CB --> LLM[Language model<br/>grounded + cited]
        LLM --> OUT[Answer + citations]
    end

    ST -.supplies.-> DR
    ST -.supplies.-> SR
```

The separation matters commercially: indexing is the slow, expensive part and
it happens **once**. Answering is what the user waits for, and it stays fast no
matter how large the library grows.

---

## 3. Indexing — turning documents into something searchable

### 3.1 The pipeline is a job queue, not a script

Each document moves through explicit states in a PostgreSQL-backed queue
(`modules/shared/schemas.py: JobStatus`):

```mermaid
stateDiagram-v2
    [*] --> queued_extract
    queued_extract --> extracting
    extracting --> analyzing_images: document has images
    extracting --> queued_embed: text only
    analyzing_images --> queued_embed: every image finished
    queued_embed --> embedding
    embedding --> queued_store
    queued_store --> storing
    storing --> done
    extracting --> failed
    embedding --> failed
```

**Why a queue rather than a loop?** Because indexing a real library is long
enough that things go wrong halfway. If the machine dies at document 400 of
500, a script starts again from zero. This design resumes: each document's
state is durable, a stage that hangs is detected by a timeout and recovered,
and stages run concurrently at independently tuned worker counts.

`analyzing_images` is a **barrier**: a document with embedded images waits
there until every one of them has finished, so its text chunks and image
chunks are stored together as one atomic unit rather than a document being
half-searchable.

### 3.2 Extraction

`modules/extractor` reads, per page:

| Format | Library |
| --- | --- |
| PDF | `pymupdf` |
| PPTX | `python-pptx` |
| DOCX | `docx2txt` |
| TXT / MD / CSV | plain reader |

Page numbers are preserved from the start — that is what later makes "open the
source at the cited page" possible. Embedded images are extracted alongside the
text and sent to the image pipeline.

### 3.3 Multimodal: images are indexed too

A slide deck is mostly pictures. Text extraction alone would miss most of its
meaning. So each embedded image is sent to a **vision-language model**
(`modules/image_analysis`), which returns a caption, a verbatim transcription
of any text in the image, and an `indexable` flag. That description is then
chunked and embedded like any other text.

The practical effect: **a diagram becomes searchable.** Ask about something
that only appears in a chart and the system can still find it.

Provider-agnostic by design — the config is `base_url` + `model` + key
(`config/image_analysis.py`), so the hosted model used for the proof of concept
can be swapped for an open model on the customer's own hardware without a code
change. Multiple keys are supported and rotated, because vision calls hit rate
limits fastest.

### 3.4 Chunking

`RecursiveCharacterTextSplitter`, **512 characters with 128 overlap**
(`modules/chunker/infrastructure/chunker.py`), splitting preferentially on
markdown headings, then paragraphs, then lines, then words.

Two decisions worth defending:

- **Why split at all?** Retrieval works best on passages, not whole documents.
  A 40-page PDF is "about" too many things to match a specific question.
- **Why the 128-character overlap?** Because a sentence that lands on a chunk
  boundary would otherwise be cut in half and match nothing. The overlap costs
  ~25% more storage and removes an entire class of silent retrieval failure.

### 3.5 Embedding

`sentence-transformers/all-MiniLM-L6-v2` (`config/worker.py`), batched 32
chunks per call.

An embedding turns text into a list of numbers positioned so that **similar
meanings sit near each other**. "Car" and "automobile" land close together
even though they share no letters. This is what makes search work by meaning
rather than by keyword.

The model runs **locally**. No document content is sent anywhere to be
embedded — relevant for any privacy question.

### 3.6 Storage

One PostgreSQL database, with `pgvector` for the embeddings:

| Table | Holds |
| --- | --- |
| `metadata` | one row per document: path, title, summary, language, author, page count |
| `chunks` | the text of every chunk, with its page number |
| `vectors` | the embedding, cosine distance via `<=>` |
| `jobs` | pipeline state |
| `extracted_images` | per-image analysis state |

**Why one database instead of a dedicated vector store?** Because a separate
vector database means two systems to deploy, back up, secure and keep
consistent. `pgvector` puts the vectors next to the metadata, so a search and
the join that resolves it are one query in one transaction. For this scale that
is straightforwardly the right trade.

Documents are de-duplicated by content hash (`modules/discoverer/domain/
hashing.py`), so re-running indexing over the same folder is cheap and
idempotent.

---

## 4. Answering — the part the user waits for

### 4.1 Hybrid retrieval: two searches, not one

This is the single most important technical decision in the system.

```mermaid
flowchart TB
    Q[Question] --> D["DENSE — vector similarity<br/>finds meaning<br/>'revenue' matches 'income'"]
    Q --> S["SPARSE — BM25 keyword<br/>finds exact terms<br/>'INV-2024-00917' matches itself"]
    D --> R[Reciprocal Rank Fusion]
    S --> R
    R --> RR[Optional cross-encoder rerank]
    RR --> T[Top K passages]
```

**Dense** search embeds the question and finds the nearest chunk vectors. It
understands meaning but is weak on rare literal strings — an invoice number or
a product code has no useful "meaning" to be near.

**Sparse** search is BM25 over the stored text (`rank_bm25`, with a shared
lowercase + stopword + Porter-stemmer tokenizer so that "running" and "ran"
score as the same term). It nails exact terms and is useless at synonyms.

They fail in *opposite* directions, which is exactly why we run both.

### 4.2 Fusion: why we combine ranks, not scores

`modules/retrieval/domain/fusion.py` — **Reciprocal Rank Fusion**:

```
score(chunk) = Σ  weight / (k + rank)          k = 60
```

The subtlety worth stating out loud, because a technical interviewer will ask:
**cosine similarity and BM25 scores are not on the same scale.** A cosine of
0.82 and a BM25 of 14.3 cannot be meaningfully added. So we throw the raw
scores away and fuse on **rank position**, which is comparable by construction.
A chunk ranked well by both retrievers rises above one that only a single
retriever liked.

Each retriever fetches `top_k × 4` candidates (`candidate_multiplier`), so a
chunk that one retriever ranks highly and the other ranks just outside its cut
still reaches the fusion step.

### 4.3 Optional reranking

A cross-encoder (`ms-marco-MiniLM-L-6-v2`) can re-score the top 50 fused
candidates by reading the question and passage *together*, which is more
accurate than comparing two independently-computed vectors.

It is **off by default** — it costs a second model load and real latency. It is
a config flag, not a rewrite: exactly the sort of accuracy/latency dial that
should be a deployment decision.

### 4.4 The context budget

`ContextBuilder` packs the highest-ranked passages into a **6000-token** budget
(`config/generation.py: max_context_tokens`), in rank order, stopping when the
budget is spent — with the deliberate exception that at least one chunk is
always kept even if it alone exceeds the budget, so a question never silently
produces an empty context.

### 4.5 Grounding: how we prevent invention

The system prompt (`modules/generation/application/prompt_builder.py`) is the
contract:

> Answer the user's question using **ONLY** the numbered context passages
> provided. Cite every claim with the bracketed number of the passage it came
> from. If the context does not contain the answer, **say you don't know based
> on the indexed documents** — do not answer from general knowledge and do not
> invent citations.

Two enforcement layers sit around that instruction, and this is the part worth
emphasising to a sceptical audience — a prompt alone is a request, not a
guarantee:

1. **Retrieval finds nothing → no LLM call happens at all.** `AnswerService.
   _prepare` returns a refusal directly. The model is never given the chance
   to answer from general knowledge.
2. **Citations are resolved against reality.** `_resolve_citations` maps the
   `[n]` markers the model actually emitted back to the real passages. A
   marker the model invents simply does not resolve and is dropped. A
   fabricated citation cannot reach the user as a real link.

That second point is deliberately defensive. The comment in the code says it
plainly: open models follow citation instructions less reliably than frontier
models, so this must not be load-bearing.

### 4.6 Citations that actually go somewhere

Each citation carries the document path, page number and job id, so clicking
one renders that page server-side with the cited passage highlighted.

Two real bugs found and fixed here are worth having ready, because they show
the difference between "it demos" and "it works":

- **64-bit id precision.** Chunk ids are 64-bit integers; JavaScript rounds
  anything past 2⁵³. `6633491387699310345` arrived at the server as
  `…311000`, matched no chunk, and the page rendered unhighlighted. Fixed by
  resolving through the string job id instead.
- **Page numbers are not universal.** A 75-slide PPTX indexes as pages 1–248,
  because the extractor paginates on its own scale. Trusting that number sent
  the reader to an unrelated slide. The stored page is now a *hint*: if the
  passage isn't there, the system searches the document for it.

---

## 5. Honest limits

Have these ready. Volunteering them is more convincing than being caught by
them.

| Limit | Detail | Mitigation |
| --- | --- | --- |
| Answer quality is capped by retrieval | If the right passage isn't retrieved, no model can answer well | Hybrid retrieval, overlap, optional reranker |
| Vision calls dominate indexing cost | A 343-image deck needs 343 VLM calls; hosted rate limits bite first | Key rotation; swap to a locally-served open VLM |
| Scanned documents need OCR | No text layer means nothing to extract | The VLM transcribes text inside images, which covers much of this |
| No cross-document reasoning | Good at "what does the contract say about X", not "compare all 40 contracts" | Out of scope by design |
| Embedding model is small | MiniLM-L6 is fast and cheap, not the most accurate available | One config line to upgrade; dimension is read from the table |
| Reranker off by default | Slightly weaker ordering than achievable | Config flag |

---

## 6. Questions you should expect

**"How is this different from just using ChatGPT?"**
ChatGPT answers from what it learned during training. This answers from *your
documents*, refuses when they don't cover the question, and shows the source
for every claim. Different guarantee entirely.

**"How do you know it isn't making things up?"**
Three mechanisms, not one. If retrieval returns nothing, no model call is made
at all — it refuses. The prompt forbids answering from general knowledge. And
citations are resolved back against the real passages, so an invented one is
dropped rather than shown. You can also click any citation and read the source
sentence yourself.

**"Do our documents leave the building?"**
Text extraction, chunking, embedding and both retrieval paths run locally.
Currently the answering model and the vision model are hosted APIs, so
retrieved passages are sent there. Both are configured as `base_url` + model +
key, so pointing them at a model on our own hardware is a configuration change,
not a rebuild. That was designed in from the start, not retrofitted.

**"Why two search methods? Isn't the vector one enough?"**
No, and the failure is easy to demonstrate. Ask for invoice `INV-2024-00917`.
Semantic search finds documents *about invoices*; it has no notion of that
exact string. Keyword search finds it instantly. Conversely, ask about
"revenue" when the document says "income" and keyword search returns nothing.
Each covers the other's blind spot.

**"Why not a dedicated vector database?"**
It would be a second system to deploy, secure, back up and keep consistent with
the first. `pgvector` keeps vectors beside the metadata, so retrieval and
resolution are one query in one database. If scale ever demands it, the vector
store sits behind an interface and can be replaced without touching retrieval
logic.

**"How fast is it?"**
Answering is roughly a second, dominated by the model call, and does not grow
meaningfully with library size. Indexing is the slow half and runs in the
background — and its cost is dominated by vision calls on image-heavy files,
not by text.

**"What happens when it doesn't know?"**
It says so. That is an explicit, tested path (`finish_reason="no_context"`),
not an accident.

**"Can it handle scanned PDFs?"**
Partially. There's no text layer to extract, but images go to the vision model,
which transcribes text it can read. A dedicated OCR stage would be the proper
fix and is a known gap.

**"How much does it cost to run?"**
The two variable costs are the answering model (per question, small) and the
vision model (per image, once at indexing). Everything else — embedding,
retrieval, storage — is local compute. Moving both models on-premise removes
the per-call cost entirely, which is why the provider-agnostic interface
matters commercially, not just architecturally.

**"What would you improve first?"**
Turn the reranker on and measure it; add a real OCR stage; and move the vision
model on-premise, since it is both the cost driver and the rate-limit
bottleneck.
