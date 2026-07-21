# OmniFile Architecture

OmniFile indexes documents through a staged pipeline: discovery, extraction, embedding and storage. Vectors are stored in a FAISS index while chunk text and metadata live in PostgreSQL. Retrieval is hybrid: dense vector search combined with BM25 lexical search, fused with Reciprocal Rank Fusion.