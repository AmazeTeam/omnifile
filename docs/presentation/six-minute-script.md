# The 6-Minute Script

Word-for-word, with timings. Roughly 900 spoken words — about 150 words a
minute, which is a calm pace, not a rush.

**Stage directions are in brackets.** Everything else is what you say.

| Segment | Time | Running |
| --- | --- | --- |
| Open — the problem | 0:40 | 0:40 |
| System 1 — RAG | 2:20 | 3:00 |
| System 2 — Agent | 2:10 | 5:10 |
| Close | 0:50 | 6:00 |

---

## 0:00 — 0:40 · Open

> Two systems. I'll take about three minutes each.
>
> Both of them solve the same underlying problem, which is this: a company
> accumulates documents faster than anyone can read them. Contracts, lectures,
> invoices, decks. The knowledge is in there. Nobody can get to it.
>
> The first system lets you **ask questions** about those documents and get an
> answer you can verify. The second one **acts** on them — it organises them by
> what they're actually about.
>
> The first is called RAG. Let me start there.

*[Pause. Move to the RAG diagram — the two-halves overview.]*

---

## 0:40 — 3:00 · System 1: RAG

### The problem — 40 seconds

> The obvious thing to try is: paste your documents into ChatGPT and ask.
>
> That fails three ways. **One**, the documents don't fit — a model can only
> read so much at once. **Two**, when the model doesn't know, it doesn't say so.
> It answers from general knowledge, confidently, and sometimes it's wrong.
> **Three**, you can't check the answer, because there's no source.
>
> In a business setting, a confident wrong answer is worse than no answer.

### The solution — 30 seconds

> So instead of giving the model everything, we retrieve only the handful of
> passages that are actually relevant, and we require the model to answer
> **only** from those, and to **cite** each one.
>
> The line I'd want you to remember is this: **the model is not allowed to
> answer from what it thinks it knows. Only from your documents.**

*[Point at the diagram — the two bands.]*

### How it works — 40 seconds

> Two halves. The top half runs **once per document**, in the background: we
> read the text, we send any images to a vision model so a diagram or a chart
> becomes searchable too, we cut everything into passages, and we convert each
> one into a set of numbers that captures its meaning. That all lands in one
> database.
>
> The bottom half runs **per question**, in about a second. And this stays fast
> no matter how big the library gets — that's the point of splitting it.

### The technical proof point — 30 seconds

*[Point at the hybrid retrieval diagram.]*

> One decision worth calling out, because it's the difference between a demo
> and something that works.
>
> We run **two** searches, not one. The first searches by meaning — so if you
> ask about "revenue" it finds a document that says "income". The second
> searches for exact words. And you need both, because if you ask for invoice
> number I-N-V-2024-00917, the meaning-based search is useless — that number
> doesn't *mean* anything. The keyword search finds it instantly.
>
> They fail in opposite directions. So we run both and merge the results.

*[Optional, only if you're ahead of time: "And we merge on rank position rather
than score, because the two searches produce numbers on completely different
scales — you can't just add them."]*

---

## 3:00 — 5:10 · System 2: The Agent

*[Switch to the agent user-flow diagram.]*

### The problem — 25 seconds

> Second system. Different job.
>
> Picture a folder with two hundred files called `Lecture 4.pdf`,
> `final_v2_FINAL.docx`, `Scan_0043.pdf`. Nobody can find anything, and nobody
> is going to spend an afternoon sorting it.
>
> Now — Windows already sorts by file type and by date. That was never the
> problem. The problem is sorting by **what the files are about**. And that
> requires actually understanding them.

### What it does — 30 seconds

> So the agent proposes a set of topic folders, shows you the plan, and **moves
> nothing until you approve it**. If you don't like the result afterwards, one
> click puts everything back.
>
> Here's a real example. Two files. One is called `Computer Vision 2.pptx`, the
> other is `ITI Recommender Systems Lecture 4.pdf`. Sorting by type gives you
> "PPTX files" and "PDF files" — useless. The agent gives you **Computer
> Vision** and **Recommender Systems**.

### The design — 45 seconds

*[Switch to the seven-node graph. Point at the colours.]*

> Now, this is where I want to be precise, because "AI organises your files"
> should make you nervous.
>
> This is a fixed workflow with seven steps. Look at the colours. **One step is
> purple — that's the only one that uses AI.** **One step is red — that's the
> only one that touches your files.** And the red one sits **behind** the amber
> gate, which is you approving it.
>
> The AI produces exactly one thing: a suggested folder *name*. It never picks
> a destination, it never moves anything, it can't delete anything. Everything
> after the purple box is ordinary code we can test.
>
> That's a deliberate choice. The fashionable design right now is an agent that
> decides its own next step. We didn't build that — because this thing moves
> people's files, and I want to be able to read the code and tell you exactly
> what it will do.

### The connection — 30 seconds

> And here's the part I like most. The agent **never opens your files**.
>
> It doesn't need to — the first system already read them during indexing and
> wrote down a summary of each one. The agent just reads those summaries back.
>
> Which means organising a whole folder costs **one** AI call. Not one per
> file. The two systems aren't separate products; the second one is built on
> what the first one already learned.

---

## 5:10 — 6:00 · Close

> So, to put it together:
>
> **System one** turns a pile of documents into something you can ask questions
> about — and every answer comes with a source you can click and check.
>
> **System two** turns a messy folder into something organised by meaning —
> with your approval, and reversible.
>
> Both are built so that the AI does the one part that genuinely needs
> judgment, and ordinary, testable code does everything else. That's not a
> limitation we ran into. That's the design.
>
> I've written both systems up in detail — architecture, the trade-offs we
> made, and an honest list of what they don't do yet. Happy to take questions.

*[Stop. Don't fill the silence.]*

---

## If you get interrupted

Short answers. Don't lose the thread — answer in one or two sentences and say
"I'll come back to that at the end" if it's deep.

| If they ask | Say |
| --- | --- |
| "How do you know it doesn't make things up?" | "Three things. If we find nothing relevant, we never call the model at all — it just says it doesn't know. The prompt forbids outside knowledge. And we check every citation against the real passage, so an invented one gets dropped." |
| "Do our documents leave the company?" | "Reading, splitting and searching all happen locally. Right now the answering model is a hosted API, so the retrieved passages go there. Moving it onto our own hardware is a config change — we built it that way on purpose." |
| "What if it puts a file in the wrong place?" | "You see the whole plan before anything moves. And if you already applied it, Undo puts every file back — we record the reverse of each move before we make it." |
| "How much does this cost to run?" | "Two variable costs: one small call per question, and one call per image at indexing time. Everything else is local compute. Both models can move in-house, which takes the per-call cost to zero." |
| "Is this just a wrapper around ChatGPT?" | "The model is one component. The retrieval, the grounding, the citation checking, the whole indexing pipeline, and the entire agent workflow are ours — and they're what make the answer trustworthy." |
| "What doesn't it do yet?" | "Scanned documents need a proper OCR stage. It won't reason across forty contracts at once. And the folder naming isn't perfectly stable between runs. Those are the next three things." |

---

## Two things to remember if you remember nothing else

1. **"The model is not allowed to answer from what it thinks it knows."**
2. **"One step uses AI. One step touches your files. And that one sits behind
   your approval."**
