"""
REAL end-to-end run of the OmniFile text pipeline. No mocks.

  * Real files on disk (.txt, .md, and a genuine PDF built with PyMuPDF)
  * Real discovery -> extraction -> chunking
  * Real sentence-transformers embeddings (all-MiniLM-L6-v2)
  * Real FAISS index persisted to disk
  * Real PostgreSQL metadata database (omnifile_test)
  * Real HousekeepingWorker cleanup

Prints the actual state of every store at each stage.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import fitz  # PyMuPDF
import numpy as np
import psycopg

from omnifile.config.worker import WorkerConfig
from omnifile.apps.worker.main import build_coordinator
from omnifile.config.scheduler import SchedulerConfig
from omnifile.apps.scheduler.housekeeping import HousekeepingWorker
from omnifile.apps.worker.text_workers import chunk_vector_id
from omnifile.modules.buffer.infrastructure.buffer import (ChunksBuffer,JobsBuffer, MetadataBuffer,VectorBuffer,)
from omnifile.modules.shared.schemas import JobStatus

# No credentials in source. Set METADATA_DATABASE_URL to your own local
# PostgreSQL instance before running this script, e.g.
#   export METADATA_DATABASE_URL="postgresql://USER:PASSWORD@localhost:5432/omnifile_test"
#   (PowerShell) $env:METADATA_DATABASE_URL = "postgresql://USER:PASSWORD@localhost:5432/omnifile_test"
# Create the empty `omnifile_test` database first; the schema is created on connect.
DB_URL = os.environ.get("METADATA_DATABASE_URL")
if not DB_URL:
    raise SystemExit("Set METADATA_DATABASE_URL to your local PostgreSQL, e.g.\n" '  postgresql://USER:PASSWORD@localhost:5432/omnifile_test')


def rule(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def make_sample_files(folder: Path) -> None:
    (folder / "readme.txt").write_text(
        "OmniFile turns unstructured files into searchable knowledge. "
        "It ingests documents, extracts their content, and stores embeddings "
        "so users can find information with semantic search.",
        encoding="utf-8",
    )
    (folder / "architecture.md").write_text(
        "# Architecture\n\n"
        "The indexing pipeline runs four independent stages: discovery, "
        "content extraction, embedding generation, and persistence. Each stage "
        "hands work to the next through a jobs buffer, so the system is "
        "resumable and idempotent.\n\n"
        "## Storage\n\n"
        "Metadata lives in PostgreSQL; vector embeddings live in a FAISS index.",
        encoding="utf-8",
    )
    # A genuine multi-page PDF.
    doc = fitz.open()
    p1 = doc.new_page()
    p1.insert_text(
        (72, 72),
        "Retrieval Engine\n\n"
        "The retrieval engine performs semantic, lexical, and hybrid search "
        "over indexed documents. It ranks results and builds citations.",
        fontsize=12,
    )
    p2 = doc.new_page()
    p2.insert_text(
        (72, 72),
        "Agentic Functionality\n\n"
        "Agents reason over the indexed knowledge and take actions on the "
        "understood files, such as opening a document at a relevant page.",
        fontsize=12,
    )
    doc.save(str(folder / "engine.pdf"))
    doc.close()


def main() -> None:
    os.environ["METADATA_DATABASE_URL"] = DB_URL

    tmp = Path(tempfile.mkdtemp(prefix="omnifile_e2e_"))
    db_path = str(tmp / "buffers.db")
    faiss_dir = str(tmp / "faiss")

    if len(sys.argv) > 1:
        docs = Path(sys.argv[1])
        if not docs.is_dir():
            print(f"Error: {docs} is not a directory.")
            return
    else:
        docs = tmp / "corpus"
        docs.mkdir()
        make_sample_files(docs)

    rule("INPUT FILES ON DISK")
    for f in sorted(docs.iterdir()):
        print(f"  {f.name:20s} {f.stat().st_size:>7d} bytes")

    # Make sure the permanent metadata table starts empty for a clean view.
    with psycopg.connect(DB_URL) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS metadata (job_id TEXT PRIMARY KEY)"
        )  # ensure exists so TRUNCATE won't fail on very first run
        conn.execute("DROP TABLE IF EXISTS metadata")
        conn.commit()

    config = WorkerConfig(
        buffers_db_path=db_path,
        faiss_index_dir=faiss_dir,
        metadata_database_url=DB_URL,
        embed_batch_size=16,
    )

    rule("BUILDING REAL PIPELINE (loads all-MiniLM-L6-v2 -- may download once)")
    coordinator = build_coordinator(config)
    print("  Pipeline built. Embedding model loaded.")

    rule("RUNNING PIPELINE: discovery -> extraction -> embedding -> storage")
    enqueued = coordinator.start(docs, recursive=True)
    print(f"  Jobs enqueued by discovery: {enqueued}")

    # ── Inspect the jobs buffer (real SQLite) ─────────────────────────────
    jobs = JobsBuffer(db_path)
    metadata_buffer = MetadataBuffer(db_path)
    chunks_buffer = ChunksBuffer(db_path)
    vector_buffer = VectorBuffer(db_path)

    done = jobs.list_by_status(JobStatus.DONE.value)
    rule("JOBS BUFFER (SQLite) — final job states")
    for job in done:
        n_chunks = len(chunks_buffer.get_by_job_id(job["job_id"]))
        n_vecs = len(vector_buffer.get_by_job_id(job["job_id"]))
        print(
            f"  {Path(job['file_path']).name:18s} status={job['status']:5s} "
            f"chunks={n_chunks} vectors={n_vecs} job_id={job['job_id'][:12]}…"
        )

    # ── Inspect PostgreSQL (real metadata DB) ─────────────────────────────
    rule("POSTGRESQL metadata table (omnifile_test)")
    with psycopg.connect(DB_URL) as conn:
        rows = conn.execute(
            "SELECT name, extension, size_bytes, page_count, "
            "left(summary, 60) AS summary FROM metadata ORDER BY name"
        ).fetchall()
        cnt = conn.execute("SELECT count(*) FROM metadata").fetchone()[0]
    print(f"  rows in metadata table: {cnt}")
    for name, ext, size, pages, summary in rows:
        print(f"  - {name} (.{ext}) size={size} pages={pages}")
        print(f"      summary: {summary!r}")

    # ── Inspect FAISS (real vector index on disk) ─────────────────────────
    vector_store = coordinator._workers[2]._vector_store  # StorageWorker's store
    rule("FAISS index (on disk)")
    print(f"  index dir : {faiss_dir}")
    print(f"  vectors   : {vector_store.size}")
    print(f"  dimension : {vector_store.dimension}")
    print(f"  files     : {[p.name for p in Path(faiss_dir).iterdir()]}")

    # Build id -> chunk text map from the buffers BEFORE cleanup.
    id_to_chunk: dict[int, tuple[str, str]] = {}
    for job in done:
        fname = Path(job["file_path"]).name
        for ch in chunks_buffer.get_by_job_id(job["job_id"]):
            vid = chunk_vector_id(job["job_id"], ch["chunk_index"])
            id_to_chunk[vid] = (fname, ch["text"])

    # ── REAL semantic search over the stored index ────────────────────────
    embedder = coordinator._workers[1]._embedder  # EmbeddingWorker's embedder
    query = "Frontend"
    qvec = np.array(
        embedder.embed([{"chunk_id": 0, "text": query}], "query")[0].vector,
        dtype=np.float32,
    )
    ids, scores = vector_store.search(qvec, top_k=3)
    rule("REAL SEMANTIC SEARCH")
    print(f"  query: {query!r}\n")
    for rank, (vid, score) in enumerate(zip(ids.tolist(), scores.tolist()), 1):
        fname, text = id_to_chunk.get(vid, ("?", "<not found>"))
        snippet = " ".join(text.split())[:90]
        print(f"  #{rank}  score={score:.4f}  [{fname}]")
        print(f"        {snippet}…")

    # ── Housekeeping cleanup (real) ───────────────────────────────────────
    rule("HOUSEKEEPING sweep (retention=0 -> release buffered artifacts)")
    housekeeper = HousekeepingWorker(
        jobs, metadata_buffer, chunks_buffer, vector_buffer,
        SchedulerConfig(done_retention_seconds=0.0),
    )
    housekeeper.sweep()

    remaining_chunks = sum(len(chunks_buffer.get_by_job_id(j["job_id"])) for j in done)
    remaining_vecs = sum(len(vector_buffer.get_by_job_id(j["job_id"])) for j in done)
    remaining_meta = sum(len(metadata_buffer.get_by_job_id(j["job_id"])) for j in done)
    print(f"  buffer chunks after cleanup : {remaining_chunks}")
    print(f"  buffer vectors after cleanup: {remaining_vecs}")
    print(f"  buffer metadata after cleanup: {remaining_meta}")

    with psycopg.connect(DB_URL) as conn:
        pg_cnt = conn.execute("SELECT count(*) FROM metadata").fetchone()[0]
    print(f"  PostgreSQL rows retained    : {pg_cnt}")
    print(f"  FAISS vectors retained      : {vector_store.size}")
    print(f"  jobs still marked done      : {len(jobs.list_by_status(JobStatus.DONE.value))}")

    rule("DONE — real files, real embeddings, real FAISS, real PostgreSQL")
    print(f"  (workspace: {tmp})")


if __name__ == "__main__":
    main()
