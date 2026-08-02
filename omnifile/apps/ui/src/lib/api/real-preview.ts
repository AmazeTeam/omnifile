import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

/**
 * apps/api/routes/preview.py's real surface, for opening a citation at the
 * passage it points at rather than at page one.
 *
 * The route returns a rendered PNG, not JSON: the page image is the payload,
 * and where it landed comes back in headers. Those headers are fetched here
 * rather than pointing an <img> straight at the URL, because the viewer needs
 * the page count to offer navigation and needs to know whether the passage
 * was actually found — an <img> exposes neither.
 *
 * Cloud has no equivalent: a tenant's files live in object storage, so
 * resolving them needs a different lookup than the local metadata-path check
 * the desktop route performs. Callers should treat preview as desktop-only.
 */

export interface RenderedPage {
  /** Object URL for the rendered page. Revoke it when done. */
  imageUrl: string;
  /** The page actually rendered, 1-based; may differ from the one requested. */
  page: number;
  pageCount: number;
  /** How many highlight boxes were drawn. 0 means the passage was not found. */
  highlights: number;
}

export interface RenderPageOptions {
  /** Absolute path of an indexed document. */
  path: string;
  /** 1-based page. Ignored when the citation resolves to a page of its own. */
  page?: number;
  /**
   * The cited document's job id. Preferred over a vector id: vector ids are
   * 64-bit integers and JavaScript rounds those past 2**53, so one arrives at
   * the server matching no chunk and the page renders unhighlighted. A job id
   * is a string and survives intact.
   */
  jobId?: string;
  /** Passage to highlight, when the caller already has it. */
  text?: string;
  signal?: AbortSignal;
}

export async function renderPage({
  path,
  page = 1,
  jobId,
  text,
  signal,
}: RenderPageOptions): Promise<RenderedPage> {
  const url = new URL("/preview/page", getApiBaseUrl());
  url.searchParams.set("path", path);
  url.searchParams.set("page", String(page));
  if (jobId) url.searchParams.set("jobId", jobId);
  // Trimmed: the server only matches on a leading fragment, and a whole chunk
  // can be long enough to bloat the query string.
  if (text) url.searchParams.set("text", text.slice(0, 400));

  const response = await fetch(url, {
    credentials: getFetchCredentials(),
    signal,
  });

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `${response.status} ${response.statusText}`
    );
  }

  const blob = await response.blob();
  return {
    imageUrl: URL.createObjectURL(blob),
    page: Number(response.headers.get("X-Page") ?? page),
    pageCount: Number(response.headers.get("X-Page-Count") ?? 1),
    highlights: Number(response.headers.get("X-Highlights") ?? 0),
  };
}
