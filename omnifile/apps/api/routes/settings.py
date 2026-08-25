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
      AnswerService immediately; VLM's calls
      TextIndexingEngine.update_vision_client so the already-running indexing
      engine picks it up too (was previously frozen at the engine's
      construction time until the backend's next start -- see
      docs/CHANGELOG.md, "VLM/embedding settings now reach the running
      indexing engine").
    - Embedding (EmbeddingConfig): deliberately NOT part of the same
      unconditional live-apply path LLM/VLM get. Changing it invalidates
      every existing vector (a fixed pgvector column width), so
      /settings/embedding refuses the change outright (409) unless the index
      is currently empty. Once that guard passes, the change DOES reach the
      running indexing engine's EmbeddingWorker too (update_embedder) --
      safe specifically because the guard guarantees no in-flight job or
      existing vector row could mismatch the new model.
    - Retrieval (RetrievalConfig.search_mode/use_reranker): searchMode is a
      live in-place mutation, like defaultTopK -- both Search and Ask read
      the same RetrievalConfig instance by reference, so no rebuild is
      needed. rerankingEnabled rebuilds search_service (reusing the already-
      built embedder/vector_store/metadata_db, only the BM25 index and,
      if turning reranking on, the cross-encoder model actually reload)
      because whether a reranker exists at all is fixed at
      HybridSearchService construction time, unlike a config field it reads
      per call.
"""
from __future__ import annotations

import logging
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from omnifile.apps.api_shared.concurrency import ASK_LIMITER
from omnifile.apps.api_shared.errors import client_safe_message
from omnifile.config.ai_provider import ExternalEgressInLocalMode, is_local_endpoint
from omnifile.apps.api_shared.wire import Provider, SettingsIn, SettingsOut, TestConnectionResult
from omnifile.modules.settings_storage.contracts.settings_store import PersistedSettings

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/settings")
def get_settings(request: Request) -> SettingsOut:
    return _settings_out(request)


@router.post("/settings")
def update_settings(payload: SettingsIn, request: Request) -> SettingsOut:
    from omnifile.config.generation import GenerationConfig
    from omnifile.config.image_analysis import ImageAnalysisConfig
    from omnifile.modules.image_analysis.infrastructure.openai_vlm import (
        OpenAICompatibleVisionClient,
    )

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

    img = request.app.state.image_config
    vlm_provider: Provider = payload.vlmProvider or request.app.state.vlm_provider
    if payload.vlmProvider and payload.vlmProvider != request.app.state.vlm_provider:
        if payload.vlmProvider == "ollama":
            img = ImageAnalysisConfig.for_ollama()
        else:
            img = ImageAnalysisConfig()

    new_img = ImageAnalysisConfig(
        base_url=payload.vlmBaseUrl or img.base_url,
        model=payload.vlmModel or img.model,
        api_keys=img.api_keys,
    )

    retrieval = request.app.state.retrieval_config
    if payload.defaultTopK is not None:
        retrieval.default_top_k = payload.defaultTopK

    # Live-read, no rebuild: HybridSearchService/RagAnswerer both hold this
    # exact RetrievalConfig instance by reference (see main.py), so mutating
    # the field in place reaches the very next Search/Ask call -- same
    # pattern as default_top_k just above.
    if payload.searchMode is not None:
        retrieval.search_mode = payload.searchMode

    # Unlike search_mode, whether a reranker exists at all is decided once,
    # at HybridSearchService construction (see retrieval/application/
    # factory.py) -- toggling the field alone would do nothing to a running
    # service. Rebuilt only when the value actually changes, reusing the
    # already-built embedder/vector_store/chunk_store/metadata_db so this
    # costs a BM25 reindex and, if turning reranking on, one cross-encoder
    # model load -- not a fresh embedding pass (same qualified reuse
    # /settings/embedding's rebuild below relies on).
    if payload.rerankingEnabled is not None and payload.rerankingEnabled != retrieval.use_reranker:
        from omnifile.modules.retrieval.application.factory import build_search_service

        retrieval.use_reranker = payload.rerankingEnabled
        request.app.state.search_service = build_search_service(
            request.app.state.worker_config,
            retrieval,
            embedder=request.app.state.embedder,
            chunk_store=request.app.state.chunk_store,
            vector_store=request.app.state.vector_store,
            metadata_db=request.app.state.metadata_db,
        )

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

    # Enforce the local-mode promise before anything is stored or applied: a
    # role selected as local whose base_url points somewhere hosted would
    # silently ship document content off the machine, and payload.baseUrl /
    # payload.vlmBaseUrl make exactly that reachable.
    #
    # Checked per role rather than through configs_for's single-provider
    # AIConfigs: LLM and VLM are chosen independently now, so llm=ollama with
    # vlm=groq is legitimate and collapsing them would reject it -- while a
    # hosted VLM endpoint under vlm=ollama would slip past a check driven by
    # the LLM provider alone.
    try:
        _verify_local_roles(provider, new_gen, vlm_provider, new_img)
    except ExternalEgressInLocalMode as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    request.app.state.generation_config = new_gen
    request.app.state.provider = provider
    request.app.state.image_config = new_img
    request.app.state.vlm_provider = vlm_provider
    _rebuild_answer_service(request)
    # Reaches the already-running indexing engine, not just the next backend
    # start -- see TextIndexingEngine.update_vision_client's docstring.
    request.app.state.indexing_engine.update_vision_client(
        OpenAICompatibleVisionClient(new_img)
    )
    _persist_current_settings(request)

    # No engine rebuild here any more: update_vision_client above reaches the
    # already-running engine directly, which is what the rebuild existed to
    # achieve and does it without churning worker threads.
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
        # base_url/model/keys -- most vision-language models are chat-capable
        # too, and this is a connectivity/credentials check, not an actual
        # image-analysis test (which would need a real image file). Reuses
        # GenerationConfig/OpenAICompatibleClient rather than inventing a
        # second client for the same OpenAI-compatible chat surface.
        cfg = GenerationConfig(base_url=img.base_url, model=img.model, api_keys=img.api_keys)
        label = f"VLM {img.model}"
    else:
        cfg = request.app.state.generation_config
        label = cfg.model

    client = OpenAICompatibleClient(cfg)
    start = time.monotonic()
    # Shares Ask's limiter: this makes a real model call, so a "test" that
    # bypassed the cap would be the obvious way around Ask's concurrency limit.
    with ASK_LIMITER.slot():
        return _run_test_connection(client, label, target, start)


def _run_test_connection(client, label, target, start) -> TestConnectionResult:
    """Perform the round-trip inside the caller's concurrency slot.

    ``label``/``target`` and the schema imports are threaded in or re-imported
    rather than read from the caller: this helper was split out when the
    limiter was added, and everything it inherited by closure became a
    NameError on the first real call.
    """
    from omnifile.modules.shared.schemas import Message, Role, TextContent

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
    from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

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

    # A NEW PgVectorStore, not just a new embedder -- the old instance still
    # has the OLD dimension cached in self._dimension even once its own
    # table's column gets widened, so every collaborator that writes/reads
    # vectors needs to be handed this new instance explicitly. Built once
    # here and threaded through, rather than left to search_service's own
    # default construction, so app.state.vector_store and the indexing
    # engine's StorageWorker end up pointing at the exact same object the
    # search path uses -- not three different PgVectorStore instances all
    # claiming to own the same table.
    dimension = len(
        request.app.state.embedder.embed([{"chunk_id": "probe", "text": "probe"}], "probe")[0].vector
    )
    new_vector_store = PgVectorStore(
        dimension=dimension,
        database_url=request.app.state.worker_config.metadata_database_url,
        embedding_model=new_config.model,
    )
    request.app.state.vector_store = new_vector_store

    # search_service rebuilt (embedding-model reload IS expected here, unlike
    # LLM/VLM changes -- this is the one settings change that's allowed to be
    # a little slower, since it only happens against an empty index).
    request.app.state.search_service = build_search_service(
        request.app.state.worker_config,
        request.app.state.retrieval_config,
        embedder=request.app.state.embedder,
        vector_store=new_vector_store,
        metadata_db=metadata_db,
    )
    # Reaches the already-running indexing engine's EmbeddingWorker AND
    # StorageWorker, not just the next backend start -- see
    # TextIndexingEngine.update_embedder/update_vector_store's docstrings.
    # Both calls are required together: update_embedder alone leaves
    # StorageWorker writing new-dimension vectors through the OLD
    # PgVectorStore instance, which fails with a dimension mismatch on the
    # very next file indexed. Safe here specifically because the guard
    # above already requires an empty index: no in-flight job holds a chunk
    # embedded under the old model, and the vector store has no rows whose
    # dimension could now mismatch.
    request.app.state.indexing_engine.update_embedder(request.app.state.embedder)
    request.app.state.indexing_engine.update_vector_store(new_vector_store)
    # AnswerService captures its `search_service` collaborator once, by
    # reference, at construction (see build_answer_service) -- it never
    # re-reads app.state.search_service on its own. Without this,
    # app.state.answer_service stays pointed at the ORPHANED old
    # HybridSearchService (old embedder dimension, and a BM25 corpus frozen
    # since whenever that orphan was last built) even though the rebuild
    # above already fixed app.state.search_service -- so GET /search would
    # work while POST /ask silently found nothing. Confirmed live: exactly
    # that split was observed after this call was missing. Same fix the
    # LLM/VLM handler above already applies for its own config change.
    _rebuild_answer_service(request)
    _persist_current_settings(request)

    logger.info(
        "Embedding settings updated: provider=%s model=%s dimension=%d",
        new_config.provider, new_config.model, dimension,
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


def _verify_local_roles(llm_provider, generation_config, vlm_provider, image_config) -> None:
    """Reject a settings change that would egress from a role marked local.

    Mirrors the startup check in apps/api/main.py deliberately: startup guards
    what was persisted earlier, this guards what is being persisted now, and a
    gap in either one is enough to leak. Raises rather than silently coercing
    the URL -- a user who typed a hosted base_url while choosing Ollama should
    be told, not quietly overridden.
    """
    offenders = {}
    if llm_provider == "ollama" and not is_local_endpoint(generation_config.base_url):
        offenders["ask"] = generation_config.base_url
    if vlm_provider == "ollama" and not is_local_endpoint(image_config.base_url):
        offenders["image_analysis"] = image_config.base_url

    if offenders:
        detail = ", ".join(f"{role}={url}" for role, url in sorted(offenders.items()))
        raise ExternalEgressInLocalMode(
            f"Local provider selected but these endpoints are not local: {detail}. "
            "Refusing to save rather than send document content off this machine."
        )


def _rebuild_answer_service(request: Request) -> None:
    """Swap in a new AnswerService AND chat agent built from the current
    config -- reuses the existing search_service/metadata_db (no embedding-
    model reload; GenerationConfig changes never touch those), so this is
    fast, not a multi-second operation. A single attribute reassignment is
    effectively atomic under the GIL: a request mid-flight already holds its
    own reference to the old service and finishes normally; anything
    resolving its dependency after this line gets the new one.

    Both are rebuilt together because /ask now goes through chat_agent, not
    answer_service directly (see apps/api/routes/ask.py) -- forgetting this
    one would leave /ask silently answering with the pre-change LLM client
    after a Settings save, exactly the failure this function already exists
    to prevent for answer_service itself."""
    from omnifile.modules.agentic.application.factory import build_chat_agent
    from omnifile.modules.generation.application.factory import build_answer_service

    request.app.state.answer_service = build_answer_service(
        request.app.state.worker_config,
        request.app.state.generation_config,
        search_service=request.app.state.search_service,
        metadata_db=request.app.state.metadata_db,
        hardened=request.app.state.prompt_hardening,
        chat_store=request.app.state.chat_store,
        retrieval_config=request.app.state.retrieval_config,
    )
    request.app.state.chat_agent = build_chat_agent(
        request.app.state.worker_config,
        request.app.state.generation_config,
        search_service=request.app.state.search_service,
        metadata_db=request.app.state.metadata_db,
        chat_store=request.app.state.chat_store,
        retrieval_config=request.app.state.retrieval_config,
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
            # The *current* vector_store's own dimension, not a fresh probe --
            # app.state.vector_store is always the object every collaborator
            # (search_service, the indexing engine's StorageWorker) actually
            # writes/reads through right now, so this is what boot needs to
            # detect drift against later (see main.py's dimension
            # reconciliation and PersistedSettings.embedding_dimension's
            # docstring for the failure this closes).
            embedding_dimension=request.app.state.vector_store.dimension,
            ollama_base_url=emb.ollama_base_url,
            default_top_k=request.app.state.retrieval_config.default_top_k,
            search_mode=request.app.state.retrieval_config.search_mode.value,
            reranking_enabled=request.app.state.retrieval_config.use_reranker,
        )
    )


def _settings_out(request: Request) -> SettingsOut:
    from omnifile.config.groq_keys import load_groq_api_keys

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
        searchMode=request.app.state.retrieval_config.search_mode,
        rerankingEnabled=request.app.state.retrieval_config.use_reranker,
        apiKeyPresent=bool(load_groq_api_keys()),
        promptHardening=request.app.state.prompt_hardening,
        injectionDemoAvailable=request.app.state.injection_demo_enabled,
        vlmProvider=request.app.state.vlm_provider,
        vlmModel=img.model,
        vlmBaseUrl=img.base_url,
        vlmApiKeyPresent=bool(load_groq_api_keys()),
    )
