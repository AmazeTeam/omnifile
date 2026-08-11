"""Settings' real backend surface -- desktop's process-wide config. Cloud's
per-tenant equivalent is apps/api_cloud/routes/settings.py; both share their
wire shape via apps/api_shared/wire.py (see docs/SETTINGS_ARCHITECTURE.md)
but resolve "current config" from a different scope (app.state here, one
TenantServices per user there), so the route bodies stay separate.

Grounding fact this whole route exists to respect: GenerationConfig,
RetrievalConfig, and WorkerConfig are plain dataclasses built once at
process startup from env vars / hardcoded defaults -- nothing about them
was runtime-configurable before this file. A Settings screen that let
someone drag a temperature slider with no real effect would be exactly
the kind of fake feature this project doesn't ship, so POST /settings
actually rebuilds the affected services in place (see _rebuild_answer_service)
rather than just recording a value nobody reads.

Scope, deliberately: only GenerationConfig (provider/model/temperature/
tokens) and RetrievalConfig.default_top_k are exposed -- both are cheap to
change live (no embedding-model reload). WorkerConfig's embedding_model_name
is NOT exposed here: changing it invalidates every existing vector, which
is an operational decision (re-embed the whole index), not a settings toggle.
"""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Request

from omnifile.apps.api_shared.errors import client_safe_message
from omnifile.apps.api_shared.wire import Provider, SettingsIn, SettingsOut, TestConnectionResult

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/settings")
def get_settings(request: Request) -> SettingsOut:
    return _settings_out(request)


@router.post("/settings")
def update_settings(payload: SettingsIn, request: Request) -> SettingsOut:
    from omnifile.config.generation import GenerationConfig

    gen = request.app.state.generation_config
    provider: Provider = payload.provider or request.app.state.provider

    # Switching provider resets to that provider's real defaults first, so a
    # stale Groq model name doesn't linger into an Ollama config (or the
    # reverse) -- explicit fields in this same request still override below.
    if payload.provider and payload.provider != request.app.state.provider:
        if payload.provider == "ollama":
            gen = GenerationConfig.for_ollama()
        else:
            gen = GenerationConfig()

    new_gen = GenerationConfig(
        base_url=payload.baseUrl or gen.base_url,
        model=payload.model or gen.model,
        api_keys=gen.api_keys,
        max_tokens=payload.maxTokens or gen.max_tokens,
        temperature=gen.temperature if payload.temperature is None else payload.temperature,
        max_context_tokens=payload.contextTokens or gen.max_context_tokens,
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
    _rebuild_answer_service(request)

    logger.info("Settings updated: provider=%s model=%s", provider, new_gen.model)
    return _settings_out(request)


@router.post("/settings/test-connection")
def test_connection(request: Request) -> TestConnectionResult:
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )
    from omnifile.modules.shared.schemas import Message, Role, TextContent

    gen = request.app.state.generation_config
    client = OpenAICompatibleClient(gen)
    start = time.monotonic()
    try:
        answer = client.generate(
            [Message(role=Role.USER, content=[TextContent(text="Reply with just 'ok'.")])]
        )
        latency_ms = int((time.monotonic() - start) * 1000)
        return TestConnectionResult(
            success=True,
            latencyMs=latency_ms,
            message=f"Connected to {gen.model} ({latency_ms}ms).",
        )
    except Exception as exc:  # noqa: BLE001 - reporting any failure reason to the UI is the point
        # Reporting the reason is the point of this endpoint, but not at the
        # cost of describing our infrastructure -- see api_shared/errors.py.
        logger.warning("Test connection failed.", exc_info=True)
        return TestConnectionResult(success=False, message=client_safe_message(exc))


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
        chat_store=request.app.state.chat_store,
    )


def _settings_out(request: Request) -> SettingsOut:
    from omnifile.config.groq_keys import load_groq_api_keys

    gen = request.app.state.generation_config
    return SettingsOut(
        provider=request.app.state.provider,
        model=gen.model,
        baseUrl=gen.base_url,
        temperature=gen.temperature,
        maxTokens=gen.max_tokens,
        contextTokens=gen.max_context_tokens,
        defaultTopK=request.app.state.retrieval_config.default_top_k,
        apiKeyPresent=bool(load_groq_api_keys()),
        promptHardening=request.app.state.prompt_hardening,
        injectionDemoAvailable=request.app.state.injection_demo_enabled,
    )
