# Sensitive Information Disclosure — AI Data Egress

Desktop. Status: implemented, tested, verified against the real client objects.
In PR #17 (open, mergeable).

## 1. The real problem

OmniFile has three independent paths that send user data to an AI provider:

| Path | What it sends |
|---|---|
| Ask | the retrieved chunk text plus the question |
| Image indexing (VLM) | the image bytes themselves, base64-encoded |
| Organization | filenames and summaries |

Settings offers "Groq (cloud)" and "Ollama (local)". The local option is the
product's answer for anyone who cannot let document content leave the machine,
so it only means something if *every* path honours it.

## 2. What was found

**Provider selection steered only Ask.** `POST /settings` called
`_rebuild_answer_service()` and nothing else. The other two paths built their
own configuration and never consulted the user's choice:

- `apps/api/main.py` called `build_text_indexing_engine(worker_config,
  metadata_db=…)` with no `image_config`, so the factory constructed
  `ImageAnalysisConfig()` — whose default `base_url` is
  `https://api.groq.com/openai/v1`.
- `apps/api/routes/organize.py` called `build_organization_agent(worker_config)`
  with no client, and the factory did `gen = GenerationConfig()` — a *fresh
  default*, ignoring `app.state.generation_config` entirely.

Net effect: selecting **Ollama (local) still uploaded every indexed image and
every filename to Groq**. The Settings screen made no privacy claim at the
time, which is the only reason this was not also a false statement to the user.

Both `ImageAnalysisConfig` and `GenerationConfig` already had a working
`for_ollama()` preset. Nothing was missing except the wiring to reach it.

**Secondary:** the Organization payload carried `author` (a person's name) and
`page_count`. Neither contributes to grouping files by topic — the prompt
weights summary, title and filename far above them.

## 3. What was fixed

**One resolution point for all three paths.** New
[`omnifile/config/ai_provider.py`](../../omnifile/config/ai_provider.py):

- `configs_for(provider)` returns `AIConfigs` — the generation *and* image
  analysis config together. A path that forgets to ask is now a visible
  omission at the call site rather than a silent default to hosted.
- `verify_local_only()` raises `ExternalEgressInLocalMode` if any resolved
  endpoint is non-local while the provider is `ollama`. Local mode fails loudly
  instead of sending content off-machine.
- `is_local_endpoint()` matches a closed host list (`localhost`, `127.0.0.1`,
  `::1`, `0.0.0.0`). Anything unrecognised counts as remote, so a typo fails
  toward "external" rather than falsely claiming local. `https://localhost.evil.com`
  is correctly rejected — the check is on the parsed hostname, not a prefix.

**Wiring, three places:**

- `apps/api/main.py` — resolves both configs from the provider at startup
  (`OMNIFILE_AI_PROVIDER=ollama` makes an install local from its first request),
  stores `app.state.image_analysis_config`, and passes `image_config=` into
  `build_text_indexing_engine`.
- `apps/api/routes/settings.py` — a provider change now resolves every path
  through `configs_for()`, and additionally rebuilds the indexing engine via
  `_rebuild_indexing_engine()`. That is required because the vision client
  lives inside the engine's worker threads; without it Settings would report
  "local" while images kept going to the previous provider. The old engine is
  `stop()`ped first (a real drain that joins the workers) so a second provider
  is not left live alongside the new one. Only on an actual provider change —
  not on every temperature tweak.
- `apps/api/routes/organize.py` + `modules/agentic/application/factory.py` —
  the factory gained a `generation_config` parameter and the route passes
  `app.state.generation_config`. The internal default remains for callers with
  no provider context (tests, worker CLI).

**Minimised payload** — `modules/agentic/application/nodes.py`: `author` and
`page_count` dropped from the organization listing; `language` kept because it
genuinely separates otherwise-similar documents. The system prompt was updated
in the same change to stop advertising signals it will never receive.

**Settings states the behaviour** at the point of choice
(`SettingsPage.tsx`), naming the three paths in hosted mode and claiming
locality only in local mode — a claim `verify_local_only()` enforces.

## 4. Key files changed

| File | Change |
|---|---|
| `omnifile/config/ai_provider.py` | new — single provider resolution + local-only enforcement |
| `omnifile/apps/api/main.py` | resolve both configs at startup; pass `image_config` to the engine |
| `omnifile/apps/api/routes/settings.py` | resolve all paths on provider change; rebuild the indexing engine; 400 on a hosted override in local mode |
| `omnifile/apps/api/routes/organize.py` | pass `app.state.generation_config` to the agent |
| `omnifile/modules/agentic/application/factory.py` | accept `generation_config` |
| `omnifile/modules/agentic/application/nodes.py` | drop `author`/`page_count`; align the prompt |
| `omnifile/apps/ui/src/features/settings/routes/SettingsPage.tsx` | provider privacy text |

## 5. Tests and verification

[`tests/unit/test_ai_data_egress.py`](../../tests/unit/test_ai_data_egress.py) — 19 tests, no network.

- Local mode: all three endpoints local, asserted as a *set* so a future fourth
  AI path that skips the provider fails here. Hosted mode asserted as the
  inverse, so the local test cannot pass by resolving nothing.
- A hosted override in local mode raises, including the vision endpoint
  specifically (the path that was actually broken and leaks the most).
- `is_local_endpoint` parametrised, including the `localhost.evil.com` case.
- **Real client objects**: `OpenAICompatibleClient` and
  `OpenAICompatibleVisionClient` are constructed and their SDK `base_url` read.
  Config being right while the client was built from something else is exactly
  the bug this file exists to prevent, so the assertion is on the object that
  makes the request. Constructing a client performs no I/O.
- Hosted Organization payload is captured through a spy LLM and swept for
  absolute paths, API-key shapes and connection strings; `author`/`page_count`
  asserted absent, filename and `language` asserted present.
- Ask's payload asserted to contain the chunk text and no paths.
- The earlier infrastructure-error sanitisation is re-asserted here, since this
  work added a new 400 path in Settings.

**Live verification** (no network calls made):

```
--- provider=groq ---
  ask             https://api.groq.com/openai/v1/   local=False
  image_analysis  https://api.groq.com/openai/v1/   local=False
  organization    https://api.groq.com/openai/v1/   local=False
--- provider=ollama ---
  ask             http://localhost:11434/v1/        local=True
  image_analysis  http://localhost:11434/v1/        local=True
  organization    http://localhost:11434/v1/        local=True
```

The settings route was also driven directly: switching to `ollama` moved both
Ask and the vision config to `localhost`, and a hosted `baseUrl` override while
in local mode was refused with `400 Local (Ollama) mode requires every AI path
to be local`.

**Regression:** 303 unit tests pass. Two `test_retrieval` failures and six
`test_organization_agent_e2e` errors are pre-existing — the e2e errors are the
non-isolated-database condition documented in `CLAUDE.md` (a
`path_normalized` unique-constraint collision with rows left by manual
testing), confirmed by re-running them with these changes stashed and getting
the identical six. Frontend builds clean (`motion` had to be installed — a
dependency from the newly merged UI work, unrelated).

## 6. Remaining risks and trade-offs

- **Filenames still go to a hosted provider in Groq mode.** They are the only
  grouping signal for unindexed files, so removing them would break
  Organization. A filename can itself be sensitive (`resignation letter
  draft.docx`). Deliberate trade, not an oversight.
- **Summaries and retrieved chunk text still go to a hosted provider in Groq
  mode.** That is inherent to hosted RAG — it is what the user selected, and
  Settings now says so.
- **Local mode is only as local as the configured Ollama URL.** The guard
  checks the hostname; it cannot tell whether something on `localhost` proxies
  onward.
- **The engine rebuild on provider change interrupts an in-flight indexing
  run**, because `stop()` drains the workers. Correctness was preferred over
  convenience: the alternative is images continuing to a provider the user just
  switched away from.
- **Cloud was not changed.** `apps/api_cloud` builds its own per-tenant
  services and is out of scope here; the shared `modules/` changes (agentic
  factory parameter, payload minimisation) benefit it automatically, but cloud
  has no provider selector to enforce.
- **`OMNIFILE_AI_PROVIDER` is read only at startup.** Runtime changes go
  through Settings, which is the enforced path; the env var is a deployment
  default, not a second source of truth.
