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
from omnifile.apps.api.routes.indexing import router as indexing_router
from omnifile.apps.api.routes.ollama import router as ollama_router
from omnifile.apps.api.routes.organize import router as organize_router
from omnifile.apps.api.routes.preview import router as preview_router
from omnifile.apps.api.routes.search import router as search_router
from omnifile.apps.api.routes.settings import router as settings_router
from omnifile.config.embedding import EmbeddingConfig
from omnifile.config.env import load_local_env
from omnifile.config.generation import GenerationConfig
from omnifile.config.image_analysis import ImageAnalysisConfig
from omnifile.config.retrieval import RetrievalConfig
from omnifile.config.worker import WorkerConfig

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


def _resolve_vector_dimension(database_url: str, embedder) -> int:
    """The vectors table's real column width if it already exists (cheap,
    no model load); only falls back to probing the embedder (what
    retrieval's own factory does) for a database nothing has indexed into
    yet. Avoids loading the embedding model a second time in the common
    case -- app.state.search_service already loaded it once.

    Takes the already-built embedder (not a model name) so the probe fallback
    works identically for either provider (local sentence-transformers or
    Ollama) -- it was hardcoded to LocalEmbeddingService before, which would
    have loaded the wrong model's dimension for an Ollama-configured install
    with nothing indexed yet."""
    import psycopg

    try:
        with psycopg.connect(database_url) as conn:
            row = conn.execute(
                "SELECT format_type(a.atttypid, a.atttypmod) AS t FROM pg_attribute a "
                "WHERE a.attrelid = 'vectors'::regclass AND a.attname = 'embedding'"
            ).fetchone()
        if row and row[0] and "(" in row[0]:
            return int(row[0].split("(")[1].rstrip(")"))
    except Exception:  # noqa: BLE001 - table doesn't exist yet; fall through to probing
        pass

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


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    load_local_env()

    from omnifile.modules.buffer.infrastructure.buffer import (
        ExtractedImagesQueue,
        JobsBuffer,
    )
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
    from omnifile.modules.text_indexing.application.factory import build_text_indexing_engine

    worker_config = WorkerConfig()
    retrieval_config = RetrievalConfig()

    # Settings persist here now -- a fresh install (load() returns None) falls
    # back to the same hardcoded (Groq-default) dataclasses as before; a
    # restart after a real Settings change now actually remembers it, which
    # it did not before this store existed (see PersistedSettings docstring).
    app.state.settings_store = PostgresSettingsStore(worker_config.metadata_database_url)
    persisted = app.state.settings_store.load()
    generation_config, image_config, embedding_config = _configs_from_persisted(persisted)

    app.state.worker_config = worker_config
    app.state.retrieval_config = retrieval_config
    app.state.generation_config = generation_config
    app.state.image_config = image_config
    app.state.embedding_config = embedding_config
    # "groq"/"ollama" tracked explicitly per role rather than inferred from
    # base_url -- Settings needs to know which is selected even if a custom
    # base_url happens to be set.
    app.state.provider = persisted.llm_provider if persisted else "groq"
    app.state.vlm_provider = persisted.vlm_provider if persisted else "groq"
    # In-process pull-progress tracking for /ollama/models/pull -- see that
    # route's module docstring for why this is polled state, not a DB table.
    app.state.model_pull_status = {}

    # Build the embedder once and share it: the search service needs it anyway,
    # and the (test-mode) benchmark reuses this exact instance instead of loading
    # the model a second time into memory.
    app.state.embedder = build_embedder(embedding_config)
    app.state.search_service = build_search_service(
        worker_config, retrieval_config, embedder=app.state.embedder
    )
    app.state.metadata_db = PostgresMetadataDB(worker_config.metadata_database_url)
    app.state.chunk_store = PostgresChunkStore(worker_config.metadata_database_url)
    app.state.jobs_queue = JobsBuffer(worker_config.metadata_database_url)
    # Read-only here: Library reports which documents completed with an image
    # that permanently failed analysis. The pipeline owns writing to it.
    app.state.image_queue = ExtractedImagesQueue(worker_config.metadata_database_url)
    app.state.vector_store = PgVectorStore(
        dimension=_resolve_vector_dimension(
            worker_config.metadata_database_url, app.state.embedder
        ),
        database_url=worker_config.metadata_database_url,
        embedding_model=embedding_config.model,
    )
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
app.include_router(indexing_router)
app.include_router(settings_router)
app.include_router(organize_router)
app.include_router(preview_router)
app.include_router(ollama_router)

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
