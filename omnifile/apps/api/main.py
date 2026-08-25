"""FastAPI entry point -- run with `uvicorn omnifile.apps.api.main:app --reload`.

Wires the real retrieval and metadata-storage layers once at startup (not
per-request -- build_search_service loads an embedding model and opens store
connections) and exposes them to routes via app.state + dependencies.py.
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from omnifile.apps.api.routes.ask import router as ask_router
from omnifile.apps.api.routes.chats import router as chats_router
from omnifile.apps.api.routes.indexing import router as indexing_router
from omnifile.apps.api.routes.licensing import router as licensing_router
from omnifile.apps.api.routes.local_models import router as local_models_router
from omnifile.apps.api.routes.ollama import router as ollama_router
from omnifile.apps.api.routes.organize import router as organize_router
from omnifile.apps.api.routes.preview import router as preview_router
from omnifile.apps.api.routes.search import router as search_router
from omnifile.apps.api.routes.settings import router as settings_router
from omnifile.config.ai_provider import ExternalEgressInLocalMode, is_local_endpoint
from omnifile.config.embedding import EmbeddingConfig
from omnifile.config.env import load_local_env
from omnifile.config.generation import GenerationConfig
from omnifile.config.image_analysis import ImageAnalysisConfig
from omnifile.config.omni import OmniPricingConfig
from omnifile.config.retrieval import RetrievalConfig
from omnifile.config.worker import WorkerConfig
from omnifile.modules.shared.schemas import SearchStrategy

logger = logging.getLogger(__name__)

# Load .env at IMPORT time, not just inside lifespan(): the benchmark-router
# registration below reads os.environ before lifespan() ever runs (it executes
# at module load, while lifespan only runs once uvicorn starts serving), so
# OMNIFILE_ENABLE_BENCHMARK in .env would otherwise be invisible to that check
# even though lifespan() itself calls load_local_env() again later (harmless,
# idempotent -- override=True just re-applies the same values).
load_local_env()

# The Vite dev server (1420), the Vite production preview (4173, `vite
# preview`'s default -- how the web build is actually verified before a real
# deployment exists), and the Tauri webview are the only real callers today,
# so this stays a short explicit allowlist rather than a wildcard.
_DEV_ORIGINS = [
    "http://localhost:1420",
    "http://127.0.0.1:1420",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    # Tauri's webview origin differs per platform, and BOTH are needed: v2
    # serves the app over a custom protocol that is "tauri://localhost" on
    # macOS/iOS but "http://tauri.localhost" on Windows/Linux/Android. Only
    # the macOS form was listed, so the packaged desktop app on Windows had
    # every request rejected by CORS -- which surfaces in the UI as a bare
    # "Failed to fetch" (a blocked request never reaches the app as an HTTP
    # error), not as anything that points at CORS.
    "tauri://localhost",
    "http://tauri.localhost",
]


class EmbeddingDimensionDrift(RuntimeError):
    """Raised at startup when the persisted embedding_dimension disagrees
    with the live `vectors` table's actual column width AND real vectors
    already exist -- see _resolve_vector_dimension's docstring for the
    failure this prevents. Refuses to start rather than silently building a
    mismatched embedder/vector_store pair: that failure mode is invisible
    until Ask (not Search -- see docs/CHANGELOG.md) is asked a question,
    by which point the symptom ("I don't know") gives no hint the real
    cause is a dimension mismatch three layers down."""


def _existing_vectors_dimension(database_url: str) -> int | None:
    """The `vectors` table's real column width, or None if the table
    doesn't exist yet (a fresh install)."""
    import psycopg

    try:
        with psycopg.connect(database_url) as conn:
            row = conn.execute(
                "SELECT format_type(a.atttypid, a.atttypmod) AS t FROM pg_attribute a "
                "WHERE a.attrelid = 'vectors'::regclass AND a.attname = 'embedding'"
            ).fetchone()
        if row and row[0] and "(" in row[0]:
            return int(row[0].split("(")[1].rstrip(")"))
    except Exception:  # noqa: BLE001 - table doesn't exist yet
        pass
    return None


def _resolve_vector_dimension(
    database_url: str,
    embedding_model_name: str,
    embedder=None,
    persisted_dimension: int | None = None,
) -> int:
    """The dimension every collaborator built this boot should agree on.

    The vectors table's real column width wins when it exists (cheap, no
    model load) -- UNLESS ``persisted_dimension`` (PersistedSettings.
    embedding_dimension, the dimension the CURRENT persisted embedding
    provider/model was last confirmed to produce) disagrees with it. That
    disagreement is exactly the failure this closes: a prior settings write
    that updated the persisted provider/model without the table ever being
    resized to match (confirmed live -- GET /search worked, POST /ask
    silently found nothing, both reading the same "current" config but one
    of them via a table stuck at the old width). An empty table can be
    healed by resizing to the persisted value; a non-empty one can't be
    silently reinterpreted without either corrupting reads or discarding
    real data, so that case refuses to start instead (see
    EmbeddingDimensionDrift).

    Falls back to probing the embedder only for a database nothing has
    indexed into yet -- a fresh install with no vectors table. ``embedder``
    lets the caller pass the one shared, already-(background-)loading
    instance instead of this constructing its own: LocalEmbeddingService
    now loads its weights on a background thread and blocks inside .embed()
    until ready (see local_embedding.py), so probing a *second*, independent
    instance here would mean loading the whole model twice into RAM for no
    reason. Passing the actual configured embedder also makes the probe
    provider-agnostic -- without it, a fresh, nothing-indexed-yet install
    configured for Ollama would get the *local* model's dimension instead of
    Ollama's, since the fallback below always constructs a
    LocalEmbeddingService. Only reached when the caller has no shared
    instance to hand in (e.g. a standalone script)."""
    existing = _existing_vectors_dimension(database_url)

    if existing is not None and persisted_dimension is not None and existing != persisted_dimension:
        import psycopg

        with psycopg.connect(database_url) as conn:
            count = conn.execute("SELECT COUNT(*) AS n FROM vectors").fetchone()[0]

        if count == 0:
            # Nothing to lose -- heal by resizing to what the persisted
            # config actually intends, the same ALTER TABLE the live
            # /settings/embedding path performs.
            logger.warning(
                "vectors table is dimension %d but persisted settings expect %d, "
                "and the table is empty -- resizing to match.",
                existing, persisted_dimension,
            )
            with psycopg.connect(database_url) as conn:
                conn.execute(
                    f"ALTER TABLE vectors ALTER COLUMN embedding TYPE vector({persisted_dimension})"
                )
                conn.commit()
            return persisted_dimension

        raise EmbeddingDimensionDrift(
            f"The vectors table is dimension {existing} with {count} row(s) stored, "
            f"but the persisted embedding settings (provider={embedding_model_name!r}) "
            f"were last confirmed to produce dimension {persisted_dimension}. Refusing "
            "to start rather than silently mix the two -- POST /settings/embedding "
            "with the provider/model that actually matches the indexed data, or "
            "remove the affected folders and re-index under the current settings."
        )

    if existing is not None:
        return existing

    if embedder is None:
        from omnifile.modules.embedding.infrastructure.local_embedding import (
            LocalEmbeddingService,
        )

        embedder = LocalEmbeddingService(embedding_model_name)
    return len(embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector)


def _configs_from_persisted(persisted):
    """Build the three provider-configs from a PersistedSettings row, or the
    real (Groq-default) dataclass defaults when nothing was ever saved (a
    fresh install). Each provider's own for_ollama() preset supplies the
    right base_url/api_key shape before persisted field overrides are
    layered on, exactly like update_settings already does for a live
    provider switch -- kept as one function so a fresh install and a restart
    after a real save go through the identical construction path."""
    if persisted is None:
        return GenerationConfig(), ImageAnalysisConfig(), EmbeddingConfig()

    gen = GenerationConfig.for_ollama() if persisted.llm_provider == "ollama" else GenerationConfig()
    gen = replace(
        gen,
        model=persisted.llm_model or gen.model,
        base_url=persisted.llm_base_url or gen.base_url,
        temperature=persisted.llm_temperature if persisted.llm_temperature is not None else gen.temperature,
        max_tokens=persisted.llm_max_tokens or gen.max_tokens,
        max_context_tokens=persisted.llm_context_tokens or gen.max_context_tokens,
    )

    img = ImageAnalysisConfig.for_ollama() if persisted.vlm_provider == "ollama" else ImageAnalysisConfig()
    img = replace(
        img,
        model=persisted.vlm_model or img.model,
        base_url=persisted.vlm_base_url or img.base_url,
    )

    emb = (
        EmbeddingConfig.for_ollama(ollama_base_url=persisted.ollama_base_url)
        if persisted.embedding_provider == "ollama"
        else EmbeddingConfig()
    )
    emb = replace(emb, model=persisted.embedding_model or emb.model)

    return gen, img, emb


def _verify_local_roles(
    llm_provider, generation_config, vlm_provider, image_config, embedding_config
) -> None:
    """Refuse to start if a role selected as local would reach a hosted host.

    Checked per role rather than through ``configs_for``'s single-provider
    ``AIConfigs``: providers are chosen independently now, so llm=ollama with
    vlm=groq is a legitimate configuration and collapsing them into one
    provider would reject it. The invariant that survives from the security
    work is narrower and still exactly right -- a role the user selected as
    local must not egress.

    Embeddings are included because they are an egress path too: the text of
    every indexed chunk is sent to whatever ``ollama_base_url`` names, and that
    value is user-settable.
    """
    offenders = {}
    if llm_provider == "ollama" and not is_local_endpoint(generation_config.base_url):
        offenders["ask"] = generation_config.base_url
    if vlm_provider == "ollama" and not is_local_endpoint(image_config.base_url):
        offenders["image_analysis"] = image_config.base_url
    if embedding_config.provider == "ollama" and not is_local_endpoint(
        embedding_config.ollama_base_url
    ):
        offenders["embedding"] = embedding_config.ollama_base_url

    if offenders:
        detail = ", ".join(f"{role}={url}" for role, url in sorted(offenders.items()))
        raise ExternalEgressInLocalMode(
            f"Local provider selected but these endpoints are not local: {detail}. "
            "Refusing to start rather than send document content off this machine."
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    load_local_env()

    from omnifile.modules.buffer.infrastructure.buffer import (
        ExtractedImagesQueue,
        JobsBuffer,
    )
    from omnifile.modules.conversation.infrastructure.postgres_chat_store import (
        PostgresChatStore,
    )
    from omnifile.modules.agentic.application.factory import build_chat_agent
    from omnifile.modules.embedding.application.factory import build_embedder
    from omnifile.modules.generation.application.factory import build_answer_service
    from omnifile.modules.metadata_storage.infrastructure.postgres import PostgresMetadataDB
    from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
        PostgresChunkStore,
    )
    from omnifile.modules.retrieval.application.factory import build_search_service
    from omnifile.modules.settings_storage.infrastructure.postgres_settings import (
        PostgresSettingsStore,
    )
    from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore
    from omnifile.modules.licensing.infrastructure.postgres_license_store import (
        PostgresLicenseStore,
    )
    from omnifile.modules.text_indexing.application.factory import build_text_indexing_engine

    worker_config = WorkerConfig()
    omni_pricing = OmniPricingConfig()

    # Settings persist here now -- a fresh install (load() returns None) falls
    # back to the same hardcoded (Groq-default) dataclasses as before; a
    # restart after a real Settings change now actually remembers it, which
    # it did not before this store existed (see PersistedSettings docstring).
    # This supersedes the security commit's bare GenerationConfig(): a
    # persisted provider choice must win over a fresh default, or every
    # restart would silently revert the user's selection.
    app.state.settings_store = PostgresSettingsStore(worker_config.metadata_database_url)
    persisted = app.state.settings_store.load()
    generation_config, image_config, embedding_config = _configs_from_persisted(persisted)

    # Reranking on by default for the desktop app, which is what makes the
    # relevance gate possible: RRF alone has no notion of "irrelevant", only
    # of "ranked lower", so Ask filled top_k with unrelated documents whenever
    # the corpus had nothing better. Defaulted here (env override) rather than
    # in RetrievalConfig's own default so benchmarks keep controlling it
    # explicitly and offline test runs don't start downloading a model --
    # persisted.reranking_enabled (set via the Settings "Reranking" toggle)
    # wins once it exists, same precedence every other persisted field here
    # already gets. OMNIFILE_DISABLE_RERANKER=1 only matters for a fresh
    # install that has never saved a Settings choice.
    #
    # default_top_k/search_mode read the same way -- these three, plus every
    # *_config above, were previously rebuilt from hardcoded dataclass
    # defaults on every restart despite Settings writing them to app_settings
    # (defaultTopK's own persistence was silently a no-op) -- found while
    # wiring search_mode's persistence, fixed here rather than left for
    # search_mode alone to newly depend on.
    retrieval_config = RetrievalConfig(
        default_top_k=(
            persisted.default_top_k
            if persisted and persisted.default_top_k is not None
            else RetrievalConfig.default_top_k
        ),
        use_reranker=(
            persisted.reranking_enabled
            if persisted and persisted.reranking_enabled is not None
            else os.environ.get("OMNIFILE_DISABLE_RERANKER") != "1"
        ),
        search_mode=(
            SearchStrategy(persisted.search_mode)
            if persisted and persisted.search_mode
            else SearchStrategy.HYBRID
        ),
    )

    app.state.worker_config = worker_config
    app.state.retrieval_config = retrieval_config
    app.state.generation_config = generation_config
    app.state.image_config = image_config
    app.state.embedding_config = embedding_config
    app.state.omni_pricing = omni_pricing
    app.state.license_store = PostgresLicenseStore(worker_config.metadata_database_url)
    # "groq"/"ollama" tracked explicitly per role rather than inferred from
    # base_url -- Settings needs to know which is selected even if a custom
    # base_url happens to be set.
    app.state.provider = persisted.llm_provider if persisted else "groq"
    app.state.vlm_provider = persisted.vlm_provider if persisted else "groq"
    # In-process pull-progress tracking for /ollama/models/pull -- see that
    # route's module docstring for why this is polled state, not a DB table.
    app.state.model_pull_status = {}

    # Fail closed before serving a single request: a role selected as local
    # whose persisted base_url points somewhere hosted would silently ship
    # document text off the machine, and persisted base_url overrides make
    # exactly that reachable (see _configs_from_persisted).
    _verify_local_roles(app.state.provider, generation_config,
                        app.state.vlm_provider, image_config, embedding_config)

    # Constructed with autostart=False (for the local provider -- Ollama has
    # no such load to defer, see build_embedder's docstring): this object is
    # needed *now*, as a reference every factory below wires in, but its
    # background load should not start until every other synchronous,
    # import-heavy step below (build_answer_service's first `import openai`,
    # several DB connections) is done. CPython's GIL means a background
    # thread doesn't get real parallelism during import-heavy work --
    # starting the load before that other heavy synchronous work just makes
    # both slower fighting over the GIL (measured ~18s in testing) instead
    # of the load truly running alongside a near-instant "Application
    # startup complete". .start() is called once, right before yield, below.
    app.state.embedder = build_embedder(embedding_config, autostart=False)
    # Built here, once, and shared -- passing it into both factories below
    # avoids each one independently probing the embedder for its output
    # dimension (which would otherwise mean two separate PgVectorStore
    # instances *and* the first probe blocking on the embedder's background
    # load). If the vectors table doesn't exist yet (fresh install),
    # _resolve_vector_dimension falls back to embedder.embed(), which
    # transparently starts the load right here instead -- correct either
    # way, just not optimized for that one-time case.
    app.state.vector_store = PgVectorStore(
        dimension=_resolve_vector_dimension(
            worker_config.metadata_database_url,
            embedding_config.model,
            embedder=app.state.embedder,
            persisted_dimension=persisted.embedding_dimension if persisted else None,
        ),
        database_url=worker_config.metadata_database_url,
        embedding_model=embedding_config.model,
    )
    app.state.metadata_db = PostgresMetadataDB(worker_config.metadata_database_url)
    app.state.search_service = build_search_service(
        worker_config,
        retrieval_config,
        embedder=app.state.embedder,
        vector_store=app.state.vector_store,
        metadata_db=app.state.metadata_db,
    )
    app.state.chat_store = PostgresChatStore(worker_config.metadata_database_url)
    app.state.chunk_store = PostgresChunkStore(worker_config.metadata_database_url)
    app.state.jobs_queue = JobsBuffer(worker_config.metadata_database_url)
    # Read-only here: Library reports which documents completed with an image
    # that permanently failed analysis. The pipeline owns writing to it.
    app.state.image_queue = ExtractedImagesQueue(worker_config.metadata_database_url)
    # Prompt-injection defences are ON, always, unless a test-mode build is
    # explicitly demoing the vulnerable path. The flag only decides whether the
    # Settings toggle is *offered*; hardening itself starts enabled either way,
    # so a demo build that is never toggled behaves exactly like a real one.
    app.state.injection_demo_enabled = (
        os.environ.get("OMNIFILE_ENABLE_INJECTION_DEMO") == "1"
    )
    app.state.prompt_hardening = True

    # Reuses the search service and metadata store just built above rather than
    # letting build_answer_service construct its own -- one embedding model
    # load and one DB connection, not two.
    app.state.answer_service = build_answer_service(
        worker_config,
        generation_config,
        search_service=app.state.search_service,
        metadata_db=app.state.metadata_db,
        hardened=app.state.prompt_hardening,
        chat_store=app.state.chat_store,
        retrieval_config=retrieval_config,
    )
    # /ask talks to this now, not answer_service directly -- the chat agent
    # decides whether a question needs search_service at all (see
    # docs/agentic/chat_agent_plan.md). answer_service above stays built (a
    # few things still reference the plain RAG shape) but is no longer on
    # the request path for /ask. Reuses search_service/metadata_db just
    # built rather than letting the factory construct its own, same reason
    # build_answer_service does above.
    app.state.chat_agent = build_chat_agent(
        worker_config,
        generation_config,
        search_service=app.state.search_service,
        metadata_db=app.state.metadata_db,
        chat_store=app.state.chat_store,
        retrieval_config=retrieval_config,
    )
    # embedder AND image_config reused, not rebuilt: without passing them
    # explicitly, the engine's own factory would construct its own hardcoded
    # LocalEmbeddingService/ImageAnalysisConfig() internally (its defaults
    # when neither is injected) -- silently ignoring the Ollama/local choice
    # made above for every real indexing job. This engine instance is reused
    # for the lifetime of the process (see docstring below the app object).
    # A later /settings VLM (or, once its empty-index guard passes,
    # embedding) change does NOT need a backend restart to reach this
    # engine: apps/api/routes/settings.py calls
    # TextIndexingEngine.update_vision_client/update_embedder on it directly
    # -- see docs/CHANGELOG.md, "VLM/embedding settings now reach the
    # running indexing engine".
    app.state.indexing_engine = build_text_indexing_engine(
        worker_config,
        metadata_db=app.state.metadata_db,
        embedder=app.state.embedder,
        image_config=app.state.image_config,
        vector_store=app.state.vector_store,
        license_store=app.state.license_store,
        omni_pricing=omni_pricing,
    )

    # Corpus evaluation (test mode only -- the router is registered below just
    # as conditionally). Reuses the embedder loaded above, and the same chat
    # client Ask uses, for query generation.
    if os.environ.get("OMNIFILE_ENABLE_BENCHMARK") == "1":
        from omnifile.modules.benchmark.application.factory import (
            build_corpus_eval_service,
        )
        from omnifile.modules.generation.infrastructure.openai_compatible import (
            OpenAICompatibleClient,
        )

        has_key = bool(generation_config.api_keys)
        llm_client = OpenAICompatibleClient(generation_config) if has_key else None

        # A separate, cost-tuned client for Auto Judge: the reply is a single
        # label, so temperature 0 makes it deterministic and max_tokens caps it
        # at a few tokens -- there is nothing to gain from the user's answering
        # settings here, and plenty to pay for.
        judge_config = replace(generation_config, temperature=0.0, max_tokens=5)
        judge_llm_client = OpenAICompatibleClient(judge_config) if has_key else None

        app.state.corpus_eval_service = build_corpus_eval_service(
            worker_config,
            embedder=app.state.embedder,
            llm_client=llm_client,
            judge_llm_client=judge_llm_client,
        )

    logger.info("apps/api ready: search, answer, and indexing engine wired.")

    # Everything synchronous and import-heavy is done -- now start the actual
    # background model load, with nothing left to contend with it for the
    # GIL. A no-op if the vector-dimension fallback above already started it.
    app.state.embedder.start()

    yield


app = FastAPI(title="OmniFile API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_DEV_ORIGINS,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
    # Response headers are hidden from browser JS unless named here. The page
    # preview reports where it landed and whether it found the passage through
    # these, so the citation viewer cannot page or warn without them.
    expose_headers=["X-Page", "X-Page-Count", "X-Highlights"],
)


@app.get("/health")
def health() -> dict[str, bool]:
    return {"reachable": True}


app.include_router(search_router)
app.include_router(ask_router)
app.include_router(chats_router)
app.include_router(indexing_router)
app.include_router(licensing_router)
app.include_router(settings_router)
app.include_router(organize_router)
app.include_router(preview_router)
app.include_router(ollama_router)
app.include_router(local_models_router)

# Retrieval-evaluation endpoints are TEST-MODE ONLY: registered solely when
# OMNIFILE_ENABLE_BENCHMARK=1, so a normal backend never exposes them. This is
# the server-side half of the frontend's VITE_ENABLE_BENCHMARK gate, and the
# counterpart to the corpus_eval_service built in lifespan() above -- without
# it that service is constructed but unreachable, and the desktop app's
# Retrieval Evaluation page reports "Benchmark backend unavailable".
if os.environ.get("OMNIFILE_ENABLE_BENCHMARK") == "1":
    from omnifile.apps.api.routes.benchmark import router as benchmark_router
    from omnifile.apps.api.routes.corpus_eval import router as corpus_eval_router

    app.include_router(benchmark_router)
    app.include_router(corpus_eval_router)
    logger.info("apps/api: benchmark + corpus-eval endpoints ENABLED (test mode).")
