"""Settings' real backend surface -- desktop's process-wide config. Cloud's
per-tenant equivalent is apps/api_cloud/routes/settings.py; both share their
wire shape via apps/api_shared/wire.py (see docs/SETTINGS_ARCHITECTURE.md)
but resolve "current config" from a different scope (app.state here, one
TenantServices per user there), so the route bodies stay separate.

Grounding fact this whole route exists to respect: GenerationConfig,
ImageAnalysisConfig, EmbeddingConfig, and RetrievalConfig are plain
dataclasses built once at process startup -- a Settings screen that let
someone drag a temperature slider with no real effect would be exactly the
kind of fake feature this project doesn't ship, so POST /settings actually
rebuilds the affected services in place (see _rebuild_answer_service) rather
than just recording a value nobody reads. Everything saved here also
write-throughs to app.state.settings_store (PostgresSettingsStore), so it
survives a process restart -- before that store existed, these dataclasses
reset to hardcoded defaults on every startup.

Scope:
    - LLM (GenerationConfig) and VLM (ImageAnalysisConfig): both provider/
      model/base_url are live-changeable. LLM's change rebuilds the running
      AnswerService immediately; VLM's does NOT rebuild the already-running
      indexing engine (see apps/api/main.py's own comment on why) -- it
      takes effect on the backend's next start, which _settings_out reports
      via nothing special: the UI states this in copy, not a flag, since
      it's true of every VLM change unconditionally.
    - Embedding (EmbeddingConfig): deliberately NOT part of this same
      live-apply path. Changing it invalidates every existing vector (a
      fixed pgvector column width), so /settings/embedding refuses the
      change outright (409) unless the index is currently empty, rather than
      silently producing dimension-mismatched search results.
"""
from __future__ import annotations

import logging
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from omnifile.apps.api_shared.errors import client_safe_message
from omnifile.apps.api_shared.wire import Provider, SettingsIn, SettingsOut, TestConnectionResult
from omnifile.modules.settings_storage.contracts.settings_store import PersistedSettings

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/settings")
def get_settings(request: Request) -> SettingsOut:
    return _settings_out(request)


@router.post("/settings")
def update_settings(payload: SettingsIn, request: Request) -> SettingsOut:
    import os

    from omnifile.config.generation import GenerationConfig
    from omnifile.config.image_analysis import ImageAnalysisConfig

    gen = request.app.state.generation_config
    provider: Provider = payload.provider or request.app.state.provider

    # Switching provider resets to that provider's real defaults first, so a
    # stale Groq model name doesn't linger into an Ollama config (or the
    # reverse) -- explicit fields in this same request still override below.
    if payload.provider and payload.provider != request.app.state.provider:
        if payload.provider == "ollama":
            gen = GenerationConfig.for_ollama()
        else:
            gen = GenerationConfig(api_key=os.environ.get("GROQ_API_KEY"))

    new_gen = GenerationConfig(
        base_url=payload.baseUrl or gen.base_url,
        model=payload.model or gen.model,
        api_key=gen.api_key,
        max_tokens=payload.maxTokens or gen.max_tokens,
        temperature=gen.temperature if payload.temperature is None else payload.temperature,
        max_context_tokens=payload.contextTokens or gen.max_context_tokens,
    )

    img = request.app.state.image_config
    vlm_provider: Provider = payload.vlmProvider or request.app.state.vlm_provider
    if payload.vlmProvider and payload.vlmProvider != request.app.state.vlm_provider:
        if payload.vlmProvider == "ollama":
            img = ImageAnalysisConfig.for_ollama()
        else:
            img = ImageAnalysisConfig(api_key=os.environ.get("GROQ_API_KEY"))

    new_img = ImageAnalysisConfig(
        base_url=payload.vlmBaseUrl or img.base_url,
        model=payload.vlmModel or img.model,
        api_key=img.api_key,
    )

    retrieval = request.app.state.retrieval_config
    if payload.defaultTopK is not None:
        retrieval.default_top_k = payload.defaultTopK

    # Security toggle, and the only setting here the server refuses on its own
    # authority. A normal backend ignores this field entirely: the client is
    # never trusted to turn off prompt-injection defences, because "the request
    # asked for it" is exactly how such a switch gets flipped by something other
    # than a person demoing it. Requires OMNIFILE_ENABLE_INJECTION_DEMO=1.
    if payload.promptHardening is not None:
        if request.app.state.injection_demo_enabled:
            request.app.state.prompt_hardening = payload.promptHardening
            if not payload.promptHardening:
                logger.warning(
                    "Prompt-injection hardening DISABLED via the test-mode demo "
                    "toggle. Answers may now be manipulated by indexed documents."
                )
        else:
            logger.warning(
                "Ignored promptHardening=%s: this backend was not started with "
                "OMNIFILE_ENABLE_INJECTION_DEMO=1.",
                payload.promptHardening,
            )

    request.app.state.generation_config = new_gen
    request.app.state.provider = provider
    request.app.state.image_config = new_img
    request.app.state.vlm_provider = vlm_provider
    _rebuild_answer_service(request)
    _persist_current_settings(request)

    logger.info(
        "Settings updated: provider=%s model=%s vlmProvider=%s vlmModel=%s",
        provider, new_gen.model, vlm_provider, new_img.model,
    )
    return _settings_out(request)


@router.post("/settings/test-connection")
def test_connection(
    request: Request, target: Literal["llm", "vlm"] = "llm"
) -> TestConnectionResult:
    from omnifile.config.generation import GenerationConfig
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )
    from omnifile.modules.shared.schemas import Message, Role, TextContent

    if target == "vlm":
        img = request.app.state.image_config
        # A plain text "reply ok" round-trip against the VLM's own
        # base_url/model/key -- most vision-language models are chat-capable
        # too, and this is a connectivity/credentials check, not an actual
        # image-analysis test (which would need a real image file). Reuses
        # GenerationConfig/OpenAICompatibleClient rather than inventing a
        # second client for the same OpenAI-compatible chat surface.
        cfg = GenerationConfig(base_url=img.base_url, model=img.model, api_key=img.api_key)
        label = f"VLM {img.model}"
    else:
        cfg = request.app.state.generation_config
        label = cfg.model

    client = OpenAICompatibleClient(cfg)
    start = time.monotonic()
    try:
        client.generate(
            [Message(role=Role.USER, content=[TextContent(text="Reply with just 'ok'.")])]
        )
        latency_ms = int((time.monotonic() - start) * 1000)
        return TestConnectionResult(
            success=True,
            latencyMs=latency_ms,
            message=f"Connected to {label} ({latency_ms}ms).",
        )
    except Exception as exc:  # noqa: BLE001 - reporting any failure reason to the UI is the point
        # Reporting the reason is the point of this endpoint, but not at the
        # cost of describing our infrastructure -- see api_shared/errors.py.
        logger.warning("Test connection failed (target=%s).", target, exc_info=True)
        return TestConnectionResult(success=False, message=client_safe_message(exc))


# ── Embedding (separate contract: refuses a live change against a non-empty
#    index, and needs an explicit Save rather than the LLM/VLM cards'
#    save-on-blur -- see module docstring). ─────────────────────────────────


class EmbeddingSettingsOut(BaseModel):
    provider: Literal["local", "ollama"]
    model: str
    ollamaBaseUrl: str
    indexedFileCount: int


class EmbeddingSettingsIn(BaseModel):
    provider: Literal["local", "ollama"] | None = None
    model: str | None = None
    ollamaBaseUrl: str | None = None


@router.get("/settings/embedding")
def get_embedding_settings(request: Request) -> EmbeddingSettingsOut:
    return _embedding_settings_out(request)


@router.post("/settings/embedding")
def update_embedding_settings(
    payload: EmbeddingSettingsIn, request: Request
) -> EmbeddingSettingsOut:
    from omnifile.config.embedding import EmbeddingConfig
    from omnifile.modules.embedding.application.factory import build_embedder
    from omnifile.modules.retrieval.application.factory import build_search_service

    metadata_db = request.app.state.metadata_db
    if metadata_db.count_files() > 0:
        raise HTTPException(
            409,
            "Changing the embedding model requires an empty index -- it "
            "invalidates every existing vector. Remove all indexed folders "
            "first, change this setting, then re-add and re-index them.",
        )
    if request.app.state.indexing_engine.status().get("active"):
        raise HTTPException(409, "Indexing is running. Pause or wait, then try again.")

    current = request.app.state.embedding_config
    new_config = EmbeddingConfig(
        provider=payload.provider or current.provider,
        model=payload.model or current.model,
        ollama_base_url=payload.ollamaBaseUrl or current.ollama_base_url,
    )

    request.app.state.embedding_config = new_config
    request.app.state.embedder = build_embedder(new_config)
    # search_service rebuilt (embedding-model reload IS expected here, unlike
    # LLM/VLM changes -- this is the one settings change that's allowed to be
    # a little slower, since it only happens against an empty index).
    request.app.state.search_service = build_search_service(
        request.app.state.worker_config,
        request.app.state.retrieval_config,
        embedder=request.app.state.embedder,
    )
    _persist_current_settings(request)

    logger.info(
        "Embedding settings updated: provider=%s model=%s",
        new_config.provider, new_config.model,
    )
    return _embedding_settings_out(request)


def _embedding_settings_out(request: Request) -> EmbeddingSettingsOut:
    emb = request.app.state.embedding_config
    return EmbeddingSettingsOut(
        provider=emb.provider,
        model=emb.model,
        ollamaBaseUrl=emb.ollama_base_url,
        indexedFileCount=request.app.state.metadata_db.count_files(),
    )


def _rebuild_answer_service(request: Request) -> None:
    """Swap in a new AnswerService built from the current config -- reuses
    the existing search_service/metadata_db (no embedding-model reload;
    GenerationConfig changes never touch those), so this is fast, not a
    multi-second operation. A single attribute reassignment is effectively
    atomic under the GIL: a request mid-flight already holds its own
    reference to the old service and finishes normally; anything resolving
    its dependency after this line gets the new one."""
    from omnifile.modules.generation.application.factory import build_answer_service

    request.app.state.answer_service = build_answer_service(
        request.app.state.worker_config,
        request.app.state.generation_config,
        search_service=request.app.state.search_service,
        metadata_db=request.app.state.metadata_db,
        hardened=request.app.state.prompt_hardening,
    )


def _persist_current_settings(request: Request) -> None:
    """Write EVERYTHING currently in app.state to the settings store, not
    just whatever this request changed -- PostgresSettingsStore.save() always
    writes the full row, so calling it with a partial PersistedSettings would
    silently reset whatever this route doesn't own back to its dataclass
    default. Shared by /settings and /settings/embedding for exactly that
    reason: neither may clobber the other's fields."""
    gen = request.app.state.generation_config
    img = request.app.state.image_config
    emb = request.app.state.embedding_config
    request.app.state.settings_store.save(
        PersistedSettings(
            llm_provider=request.app.state.provider,
            llm_model=gen.model,
            llm_base_url=gen.base_url,
            llm_temperature=gen.temperature,
            llm_max_tokens=gen.max_tokens,
            llm_context_tokens=gen.max_context_tokens,
            vlm_provider=request.app.state.vlm_provider,
            vlm_model=img.model,
            vlm_base_url=img.base_url,
            embedding_provider=emb.provider,
            embedding_model=emb.model,
            ollama_base_url=emb.ollama_base_url,
            default_top_k=request.app.state.retrieval_config.default_top_k,
        )
    )


def _settings_out(request: Request) -> SettingsOut:
    import os

    gen = request.app.state.generation_config
    img = request.app.state.image_config
    return SettingsOut(
        provider=request.app.state.provider,
        model=gen.model,
        baseUrl=gen.base_url,
        temperature=gen.temperature,
        maxTokens=gen.max_tokens,
        contextTokens=gen.max_context_tokens,
        defaultTopK=request.app.state.retrieval_config.default_top_k,
        apiKeyPresent=bool(os.environ.get("GROQ_API_KEY")),
        promptHardening=request.app.state.prompt_hardening,
        injectionDemoAvailable=request.app.state.injection_demo_enabled,
        vlmProvider=request.app.state.vlm_provider,
        vlmModel=img.model,
        vlmBaseUrl=img.base_url,
        vlmApiKeyPresent=bool(os.environ.get("GROQ_API_KEY")),
    )
