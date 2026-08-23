"""Composition root for the retrieval layer."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.retrieval.application.search_services import HybridSearchService
    from omnifile.modules.retrieval.contracts.reranker import IReranker
    from omnifile.modules.storage.contracts.vector_store import IVectorStore


def build_search_service(
    worker_config: "WorkerConfig",
    retrieval_config: "Optional[RetrievalConfig]" = None,
    *,
    embedder: "Optional[EmbeddingService]" = None,
    chunk_store: "Optional[ChunkStore]" = None,
    vector_store: "Optional[IVectorStore]" = None,
    metadata_db: "Optional[MetadataDB]" = None,
    reranker: "Optional[IReranker]" = None,
) -> "HybridSearchService":
    """Wire a HybridSearchService over the existing pgvector and PostgreSQL stores."""
    from omnifile.config.retrieval import RetrievalConfig
    from omnifile.modules.retrieval.application.dense_retriever import DenseRetriever
    from omnifile.modules.retrieval.application.search_services import HybridSearchService
    from omnifile.modules.retrieval.application.sparse_retriever import BM25Retriever

    retrieval_config = retrieval_config or RetrievalConfig()

    if embedder is None:
        from omnifile.modules.embedding.infrastructure.local_embedding import (
            LocalEmbeddingService,
        )

        embedder = LocalEmbeddingService(worker_config.embedding_model_name)
    if chunk_store is None:
        from omnifile.modules.metadata_storage.infrastructure.postgres_chunks import (
            PostgresChunkStore,
        )

        chunk_store = PostgresChunkStore(worker_config.metadata_database_url)
    if metadata_db is None:
        from omnifile.modules.metadata_storage.infrastructure.postgres import (
            PostgresMetadataDB,
        )

        metadata_db = PostgresMetadataDB(worker_config.metadata_database_url)
    if vector_store is None:
        from omnifile.modules.storage.infrastructure.vectore_store_repo import PgVectorStore

        dimension = len(
            embedder.embed([{"chunk_id": 0, "text": "probe"}], "probe")[0].vector
        )
        vector_store = PgVectorStore(
            dimension=dimension,
            database_url=worker_config.metadata_database_url,
            embedding_model=worker_config.embedding_model_name,
        )
    if reranker is None and retrieval_config.use_reranker:
        from omnifile.modules.retrieval.infrastructure.cross_encoder_reranker import (
            CrossEncoderReranker,
        )

        reranker = CrossEncoderReranker(
            model_name=retrieval_config.reranker_model,
            batch_size=retrieval_config.reranker_batch_size,
        )

    return HybridSearchService(
        dense=DenseRetriever(embedder, vector_store),
        sparse=BM25Retriever(chunk_store),
        chunk_store=chunk_store,
        config=retrieval_config,
        metadata_db=metadata_db,
        reranker=reranker,
    )
