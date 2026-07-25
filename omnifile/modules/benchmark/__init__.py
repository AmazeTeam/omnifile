"""Retrieval benchmark module.

Evaluates OmniFile's retrieval pipeline (parsing -> image VLM -> chunking ->
embedding -> hybrid retrieval -> citations) against human relevance judgments.
Scope is retrieval only; the LLM-generated answer is out of scope.

Hexagonal layout:
    domain/          -- pure entities + metric functions (no I/O)
    contracts/       -- storage ports (dataset / judgment / run stores)
    infrastructure/  -- JSONL/filesystem adapters for those ports
    application/     -- runner (drives the real ISearchService), evaluation,
                        exporter, and the BenchmarkService facade

All benchmark data lives under the repo-root ``benchmarks/`` directory as
JSON/JSONL, keeping it portable and out of the product database.
"""
