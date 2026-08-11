import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";
import type { ChatMessage, ChatSummary } from "./types";

/**
 * apps/api/routes/chats.py (desktop) and apps/api_cloud/routes/chats.py
 * (cloud) expose the identical shape -- getApiBaseUrl() (backend-mode.ts)
 * is the only thing that decides which backend this talks to. Same
 * hand-written-fetch style as real-search.ts/real-ask.ts, not worth an
 * OpenAPI toolchain yet for three routes.
 */

async function asJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `${response.status} ${response.statusText}`
    );
  }
  return (await response.json()) as T;
}

export async function listChats(): Promise<ChatSummary[]> {
  const response = await fetch(new URL("/chats", getApiBaseUrl()), {
    credentials: getFetchCredentials(),
  });
  return asJson<ChatSummary[]>(response);
}

export async function getChatMessages(chatId: string): Promise<ChatMessage[]> {
  const response = await fetch(new URL(`/chats/${chatId}/messages`, getApiBaseUrl()), {
    credentials: getFetchCredentials(),
  });
  return asJson<ChatMessage[]>(response);
}

export async function deleteChat(chatId: string): Promise<void> {
  const response = await fetch(new URL(`/chats/${chatId}`, getApiBaseUrl()), {
    method: "DELETE",
    credentials: getFetchCredentials(),
  });
  await asJson<{ deleted: boolean }>(response);
}
