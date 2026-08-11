# Conversation Memory & Chats (as built)

Ask remembers prior turns within the same chat, and supports multiple named,
persisted chats — list, switch, delete — from a collapsible tray. Both ship
identically on desktop (`apps/api`) and cloud (`apps/api_cloud`).

---

## The shape of it

A **chat** is `chat_sessions` (`id`, `title`, `created_at`, `updated_at`) plus
its **messages**, `chat_messages` (`session_id` FK `ON DELETE CASCADE`,
`role`, `text`, `citations`, `created_at`). Same PostgreSQL database
everything else lives in — no separate store, no new technology. Neither
table has a `user_id` column: desktop has no multi-user concept, and cloud's
per-tenant database *is* the isolation boundary (same reasoning `metadata`/
`chunks` already use).

`id` is **client-generated** (`crypto.randomUUID()`), the same convention the
frontend already used for individual turn ids. The first `POST /ask` for a
brand-new chat creates its `chat_sessions` row implicitly — there is no
`POST /chats`. A chat's title is derived once, from its first question
(truncated to 60 chars — `modules/conversation/domain/titles.py`), and never
changes after that, matching the ChatGPT/Claude convention users already
know. No LLM call for titling; that's a real feature with its own cost, not
something v1 needs.

---

## Where history enters the prompt

`AnswerService` (`modules/generation/application/answer_service.py`) is a
long-lived singleton — one per process on desktop, one per tenant (cached
for the process lifetime) on cloud — so it never holds per-conversation data
itself. Conversation state lives entirely in an injected `ChatStore`
(`modules/conversation/contracts/chat_store.py`), keyed by whatever
`chat_id` a call passes in. A caller that omits `chat_id` gets exactly
today's stateless behaviour: nothing fetched, nothing persisted, every
existing test/caller unaffected.

When a `chat_id` is given, `AnswerService._prepare()` fetches the last
`GenerationConfig.history_window` messages (default 10 = 5 exchanges) via
`ChatStore.get_recent_messages()`, converts each to an LLM `Message`, and
`PromptBuilder.build()` inserts them **between the system prompt and the
current (fenced) question** — never replacing it. The current question stays
structurally last on purpose: the existing prompt-injection defence ("the
last thing the model reads is trusted," see `docs/security/`) is about that
message's *position*, and history is inserted before it without touching
that guarantee.

Persistence happens once the final `Answer` is available — inside
`StreamedAnswer`'s resolve step for streaming, at the end of `.answer()` for
non-streaming — via `ChatStore.append_exchange()`, which upserts the session
(title set only on first insert) and inserts both the question and answer
messages in one call. A refusal ("I don't know based on the indexed
documents") is persisted too: the user asked it in this chat and will see it
again on reload, so leaving it out would make the persisted history diverge
from what was actually shown.

### Historical turns and prompt-injection hardening

A historical **user** turn gets the same `sanitize_untrusted_text()`
treatment the *current* question already gets (`prompt_builder.py`) — a
prior question could itself have been pasted from an untrusted document, and
a later replay is exactly the kind of surface a forged fence token would
try to exploit. A historical **assistant** turn is this service's own prior
output, not attacker-controlled, so it passes through unsanitized.

---

## Known v1 simplifications

* **History window is message-count-based, not token-budgeted.**
  `ContextBuilder`'s token budget only accounts for retrieved-context blocks,
  not history. A small fixed window (10 messages) is very unlikely to
  overflow a real model's context in practice; a fully unified context+
  history token budget is real added complexity for a problem this doesn't
  hit yet. Revisit if it does.
* **`finish_reason`/`warnings` aren't persisted.** `chat_messages` stores
  role/text/citations only. Reloading a chat whose answer was a refusal
  therefore renders it with normal answer styling instead of the muted
  "no_context" treatment — a cosmetic gap, not a functional one.
* **No cross-chat concurrency limit beyond what already existed.** Each chat
  is single-flight (one question in flight at a time within that chat, same
  reasoning the original single-chat design had), but asking in one chat
  while another streams is allowed — multi-chat exists specifically to make
  that useful.

---

## Frontend

`omnifile/apps/ui/src/features/ask/state/chats-store.ts` holds the chat list
(server state, refetched via `GET /chats`, never persisted locally — avoids
drifting from the database) and `activeChatId` (persisted, so relaunching
returns to the same chat). `ask-store.ts` keys its turns by chat id
(`turnsByChat: Record<string, AskTurn[]>`) instead of one flat list.

The tray (`features/ask/components/ChatTray.tsx`) mirrors `NavRail.tsx`'s
collapse/resize implementation to the right edge of the window — the one
real, currently-live collapsible-panel pattern in this codebase, chosen over
introducing a `Sheet`/drawer primitive or the installed-but-unused
`react-resizable-panels` for the first time here. Same `useUIStore`-backed
persisted width/collapse state, same bespoke pointer-drag resize, mirrored
math (`window.innerWidth - e.clientX` since the tray is flush against the
right edge, not the left).
