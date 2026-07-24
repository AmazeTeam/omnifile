import type { AskOptions, StreamedAnswer } from "./client";
import type { Answer, AnswerDelta } from "./types";

/**
 * The real streaming client for apps/api/routes/ask.py's Server-Sent Events.
 * Hand-written for the same reason real-search.ts is: one route isn't worth
 * an OpenAPI toolchain yet. Parses SSE frames off the raw response body
 * rather than the browser's native EventSource, which only supports GET --
 * this needs POST (a question can be arbitrarily long) and cancellation.
 */
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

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

export async function realAsk(question: string, opts: AskOptions = {}): Promise<StreamedAnswer> {
  const response = await fetch(new URL("/ask", API_BASE_URL), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, topK: opts.topK ?? 5 }),
    signal: opts.signal,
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

  async function* deltas(): AsyncGenerator<AnswerDelta> {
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
            yield parsed.data as AnswerDelta;
          } else if (parsed?.event === "done") {
            resolveAnswer(parsed.data as Answer);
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

  return { deltas: deltas(), answer };
}
