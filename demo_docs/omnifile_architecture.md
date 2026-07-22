# OmniFile Architecture

OmniFile indexes documents through a staged pipeline: discovery, extraction, embedding and storage. Vectors, chunk text, and metadata all live together in PostgreSQL, with vector search powered by the pgvector extension. Retrieval is hybrid: dense vector search combined with BM25 lexical search, fused with Reciprocal Rank Fusion.