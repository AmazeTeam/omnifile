"""Settings' per-tenant backend surface -- the cloud equivalent of desktop's
apps/api/routes/settings.py, flagged as open work in HANDOFF.md's "Next
milestone" section until now.

Same wire shape as desktop (SettingsIn/SettingsOut/TestConnectionResult,
shared via apps/api_shared/wire.py -- see docs/SETTINGS_ARCHITECTURE.md), but
"current config" resolves to the signed-in user's own TenantServices instead
of one process-wide app.state. Same reason desktop's POST /settings actually
rebuilds AnswerService rather than recording a value nobody reads: this
mutates that tenant's TenantServices in place, so a lowered max-tokens
visibly truncates that user's next real Ask answer.

Deliberately out of scope, same as desktop: WorkerConfig.embedding_model_name
isn't exposed (re-embedding is an operational decision, not a toggle). Also
out of scope here specifically: a per-tenant API key. GROQ_API_KEYS stays one
shared, server-side, environment-level secret pool for every tenant (see
HANDOFF.md's environment variable reference) -- apiKeyPresent reports whether
that shared pool is configured, not a per-user credential.
"""
from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends

from omnifile.apps.api_cloud.dependencies import get_tenant_services
from omnifile.apps.api_cloud.tenant_services import TenantServices
from omnifile.apps.api_shared.errors import client_safe_message
from omnifile.apps.api_shared.wire import Provider, SettingsIn, SettingsOut, TestConnectionResult
from omnifile.config.generation import GenerationConfig

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/settings")
def get_settings(services: TenantServices = Depends(get_tenant_services)) -> SettingsOut:
    return _settings_out(services)


@router.post("/settings")
def update_settings(
    payload: SettingsIn, services: TenantServices = Depends(get_tenant_services)
) -> SettingsOut:
    gen = services.generation_config
    provider: Provider = payload.provider or services.provider

    # Switching provider resets to that provider's real defaults first, same
    # reasoning as desktop's route: an explicit field in this same request
    # still overrides below, this just stops a stale Groq model name from
    # lingering into a freshly-selected Ollama config or vice versa.
    if payload.provider and payload.provider != services.provider:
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

    if payload.defaultTopK is not None:
        services.retrieval_config.default_top_k = payload.defaultTopK

    services.generation_config = new_gen
    services.provider = provider
    _rebuild_answer_service(services)

    logger.info("Cloud settings updated: provider=%s model=%s", provider, new_gen.model)
    return _settings_out(services)


@router.post("/settings/test-connection")
def test_connection(services: TenantServices = Depends(get_tenant_services)) -> TestConnectionResult:
    from omnifile.modules.generation.infrastructure.openai_compatible import (
        OpenAICompatibleClient,
    )
    from omnifile.modules.shared.schemas import Message, Role, TextContent

    gen = services.generation_config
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
        logger.warning("Test connection failed.", exc_info=True)
        return TestConnectionResult(success=False, message=client_safe_message(exc))


def _rebuild_answer_service(services: TenantServices) -> None:
    """Swap in a new AnswerService AND chat agent built from this tenant's
    current config -- reuses the existing search_service/metadata_db (no
    embedding-model reload), same reasoning as desktop's
    _rebuild_answer_service (which also rebuilds both, for the same reason:
    /ask goes through chat_agent now, not answer_service directly)."""
    from omnifile.modules.agentic.application.factory import DISABLED, build_chat_agent
    from omnifile.modules.generation.application.factory import build_answer_service

    services.answer_service = build_answer_service(
        services.worker_config,
        services.generation_config,
        search_service=services.search_service,
        metadata_db=services.metadata_db,
        chat_store=services.chat_store,
    )
    services.chat_agent = build_chat_agent(
        services.worker_config,
        services.generation_config,
        search_service=services.search_service,
        metadata_db=services.metadata_db,
        chat_store=services.chat_store,
        organization_agent_factory=DISABLED,
        plan_registry=DISABLED,
    )


def _settings_out(services: TenantServices) -> SettingsOut:
    from omnifile.config.groq_keys import load_groq_api_keys

    gen = services.generation_config
    return SettingsOut(
        provider=services.provider,
        model=gen.model,
        baseUrl=gen.base_url,
        temperature=gen.temperature,
        maxTokens=gen.max_tokens,
        contextTokens=gen.max_context_tokens,
        defaultTopK=services.retrieval_config.default_top_k,
        apiKeyPresent=bool(load_groq_api_keys()),
    )
