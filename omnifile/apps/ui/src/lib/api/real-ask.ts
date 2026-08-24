import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";
import type { AskOptions, StreamedAnswer } from "./client";
import type { Answer, AskStreamEvent } from "./types";

/**
 * apps/api/routes/ask.py (desktop) and apps/api_cloud/routes/ask.py (cloud)
 * expose the identical SSE contract -- getApiBaseUrl() (backend-mode.ts) is
 * the only thing that decides which backend this talks to. Parses SSE
 * frames off the raw response body rather than the browser's native
 * EventSource, which only supports GET -- this needs POST (a question can
 * be arbitrarily long) and cancellation.
 */
interface SseFrame {
  event: string;
  data: unknown;
}

function parseFrame(frame: string): SseFrame | null {
  let event = "message";
  let data = "";
  for (const line of frame.split("\n")) {
    if (line.startsWith("event: ")) event = line.slice(7);
    else if (line.startsWith("data: ")) data = line.slice(6);
  }
  if (!data) return null;
  return { event, data: JSON.parse(data) };
}

/**
 * Backfills array fields the wire contract guarantees but an older/mismatched
 * backend process might omit (e.g. `warnings`, added alongside prompt-
 * injection hardening) -- a `done` frame missing one used to crash the whole
 * page with "Cannot read properties of undefined (reading 'length')" the
 * moment AskEntry rendered it, instead of just showing an answer with no
 * warnings.
 */
function normalizeAnswer(data: unknown): Answer {
  const raw = (data ?? {}) as Partial<Answer>;
  return {
    text: raw.text ?? "",
    citations: raw.citations ?? [],
    finishReason: raw.finishReason ?? "stop",
    promptTokens: raw.promptTokens,
    completionTokens: raw.completionTokens,
    warnings: raw.warnings ?? [],
  };
}

export async function realAsk(question: string, opts: AskOptions): Promise<StreamedAnswer> {
  const response = await fetch(new URL("/ask", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    // 30, not 5: a correct answer can sit well outside the top handful of
    // hybrid-search hits when the corpus repeats the query's own words very
    // densely (e.g. a whole corpus about "indexing workers" makes BM25's
    // per-term weighting for "indexing"/"workers" nearly worthless, so the
    // one genuinely relevant chunk can rank in the 20s on term frequency
    // alone even with a correct dense-embedding match -- confirmed two
    // separate real cases ranking at #22 and #26). Raising how many
    // candidates reach the LLM is a request-shape change, not a retrieval-
    // algorithm one -- the underlying ranking is untouched.
    body: JSON.stringify({
      question,
      topK: opts.topK ?? 30,
      chatId: opts.chatId,
      scopeJobIds: opts.scopeJobIds,
    }),
    signal: opts.signal,
    // See getFetchCredentials: cloud needs the session cookie, desktop must
    // not request credentials (apps/api sets no allow_credentials, so an
    // "include" request fails CORS -- here at the preflight).
    credentials: getFetchCredentials(),
  });

  if (!response.ok || !response.body) {
    throw new Error(`Ask request failed: ${response.status} ${response.statusText}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();

  let resolveAnswer!: (answer: Answer) => void;
  let rejectAnswer!: (err: unknown) => void;
  const answer = new Promise<Answer>((resolve, reject) => {
    resolveAnswer = resolve;
    rejectAnswer = reject;
  });

  async function* events(): AsyncGenerator<AskStreamEvent> {
    let buffer = "";
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        let frameEnd = buffer.indexOf("\n\n");
        while (frameEnd !== -1) {
          const parsed = parseFrame(buffer.slice(0, frameEnd));
          buffer = buffer.slice(frameEnd + 2);

          if (parsed?.event === "delta") {
            yield { kind: "delta", ...(parsed.data as { text: string }) };
          } else if (parsed?.event === "tool_call") {
            const data = parsed.data as { callId: string; name: string; arguments: Record<string, unknown> };
            yield { kind: "toolCall", ...data };
          } else if (parsed?.event === "tool_result") {
            const data = parsed.data as { callId: string; name: string; summary: string };
            yield { kind: "toolResult", ...data };
          } else if (parsed?.event === "done") {
            resolveAnswer(normalizeAnswer(parsed.data));
            return;
          } else if (parsed?.event === "error") {
            rejectAnswer(new Error((parsed.data as { message: string }).message));
            return;
          }
          frameEnd = buffer.indexOf("\n\n");
        }
      }
      // The response body ended with neither a `done` nor an `error` frame --
      // only reachable via a client-initiated abort (Stop/Esc); a clean
      // completion always emits `done` first. Reject with the same
      // AbortError shape `fetch` itself throws so callers check one thing.
      rejectAnswer(new DOMException("Ask stream cancelled", "AbortError"));
    } catch (err) {
      rejectAnswer(err);
    }
  }

  return { events: events(), answer };
}
