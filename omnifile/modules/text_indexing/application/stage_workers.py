"""
Text-pipeline stage workers.

Purpose:
    Consumer loops that advance a single indexing job through exactly one
    pipeline stage. Each worker claims a job from the Jobs Buffer *by status*,
    runs one stage using the existing stage components, writes that stage's
    artifacts to the appropriate buffer, and advances the job's status.

Where it fits in the pipeline:
    Discovery --> [ExtractionWorker] --> [EmbeddingWorker] --> [StorageWorker] --> done
    queued_extract -> extracting -> queued_embed -> embedding -> queued_store -> storing -> done

Depends on (existing components -- do not reimplement):
    - buffer.contracts.buffer.IJobQueue          (JobsBuffer): claim/advance jobs
    - buffer.contracts.buffer.IArtifactBuffer     (Metadata/Chunks/Vector buffers)
    - modules/shared/schemas.py (JobStatus)       : status vocabulary
    - extractor.domain.extraction_orchestrator.ExtractionOrchestrator
    - chunker.contracts.chunker.IChunker
    - embedding.contracts.embedding_service.EmbeddingService
    - metadata_storage.contracts.metadata_db.MetadataDB
    - storage.contracts.vector_store.IVectorStore

Called by:
    - text_indexing.application.worker_orchestrator.WorkerOrchestrator runs each
      worker's run_once() in a dedicated thread loop.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from omnifile.modules.shared import error_policies as codes
from omnifile.modules.shared.schemas import (
    BasicMetadata,
    ChunkRecord,
    InferredMetadata,
    JobStatus,
)
from omnifile.modules.extractor.contracts.extractor import Extractor  # noqa: F401  (typing)

if TYPE_CHECKING:
    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import (
        IArtifactBuffer,
        IImageJobQueue,
        IJobQueue,
    )
    from omnifile.modules.chunker.contracts.chunker import IChunker
    from omnifile.modules.embedding.contracts.embedding_service import EmbeddingService
    from omnifile.modules.extractor.domain.extraction_orchestrator import (
        ExtractionOrchestrator,
    )
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.storage.contracts.vector_store import IVectorStore

logger = logging.getLogger(__name__)

# Mask to keep vector ids inside the positive int64 range (63 bits) -- pgvector's
# vector_id column is a BIGINT.
_ID_MASK = (1 << 63) - 1


def chunk_vector_id(job_id: str, image_index: int, chunk_index: int) -> int:
    """Deterministic positive int64 id for a (job_id, image_index, chunk_index).

    The vector store keys embeddings by stable int64 ids (see IVectorStore.add).
    A blake2b digest of ``"{job_id}:{image_index}:{chunk_index}"`` masked to 63
    bits gives a reproducible id so re-indexing overwrites rather than
    duplicates, and so search hits can be joined back to their chunk.
    ``image_index == -1`` is a document text chunk; ``>= 0`` is text from the
    m-th image -- included in the digest so the two never collide.
    """
    digest = hashlib.blake2b(
        f"{job_id}:{image_index}:{chunk_index}".encode("utf-8"), digest_size=8
    ).digest()
    return int.from_bytes(digest, "big") & _ID_MASK


def _encode_chunk_id(image_index: int, chunk_index: int) -> str:
    """Opaque handle passed through the EmbeddingService and back, so a returned
    vector maps to exactly one (image_index, chunk_index) chunk."""
    return f"{image_index}:{chunk_index}"


def _decode_chunk_id(chunk_id) -> tuple[int, int]:
    image_index, chunk_index = str(chunk_id).split(":")
    return int(image_index), int(chunk_index)


def _parse_dt(value):
    """Parse an ISO timestamp string back to datetime; pass through None/datetime."""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


class ExtractionWorker:
    """
    Responsibility:
        Advance one job from ``queued_extract`` to ``queued_embed``: extract the
        file's content, chunk it, and record chunks + inferred metadata.

    Collaborators:
        JobsBuffer (IJobQueue); ChunksBuffer & MetadataBuffer (IArtifactBuffer);
        ExtractionOrchestrator; IChunker.

    Expected lifecycle:
        Long-lived; created by the factory and polled in a thread loop by the
        WorkerOrchestrator until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        chunks_buffer: "IArtifactBuffer",
        metadata_buffer: "IArtifactBuffer",
        extracted_images: "IImageJobQueue",
        extractor: "ExtractionOrchestrator",
        chunker: "IChunker",
        config: "WorkerConfig",
        image_scratch_dir: str = "data/images",
    ) -> None:
        self._jobs = jobs
        self._chunks_buffer = chunks_buffer
        self._metadata_buffer = metadata_buffer
        self._extracted_images = extracted_images
        self._extractor = extractor
        self._chunker = chunker
        self._config = config
        self._image_scratch_dir = Path(image_scratch_dir)

    def run_once(self) -> bool:
        """
        Process exactly one queued extraction job, if one is available.

        Returns True if a job was claimed and handled (success or recorded
        failure); False if the queue had no ``queued_extract`` job.
        """
        job = self._jobs.claim_next(
            JobStatus.QUEUED_EXTRACT.value, JobStatus.EXTRACTING.value
        )
        if job is None:
            return False

        job_id = job["job_id"]
        path = Path(job["file_path"])

        try:
            documents = self._extractor.extract(path)
            non_empty_docs = [doc for doc in documents if doc.page_content]

            # Embedded images become their own analysis jobs; the document then
            # waits on them at the barrier before it can embed/store. Done
            # before the "nothing extracted" check below: a scanned PDF has no
            # text (non_empty_docs is empty) but may still carry images, and
            # those alone are enough to index the file.
            image_count = self._enqueue_images(job_id, path)

            # Chunk each page/slide separately (not one joined string) so a
            # chunk never straddles a page boundary and can be attributed to
            # the page/slide it actually came from. DOCX/TXT extraction yields
            # exactly one "page" (the whole file), so this degrades to the old
            # joined-text behaviour for those formats. Text chunks default to
            # image_index = -1 / source_kind = 'text' in the buffer.
            chunk_rows = []
            next_index = 0
            for doc in non_empty_docs:
                page_number = doc.metadata.get("page") or doc.metadata.get("slide")
                for chunk in self._chunker.chunk(doc.page_content, job_id):
                    chunk_rows.append({
                        "job_id": job_id,
                        "chunk_index": next_index,
                        "text": chunk.text,
                        "start_offset": chunk.start_offset,
                        "end_offset": chunk.end_offset,
                        "page_number": page_number,
                        "section_title": chunk.section_title,
                    })
                    next_index += 1

            # A file with neither text nor images has nothing to index.
            if not chunk_rows and image_count == 0:
                self._fail(job_id, codes.ERR_EXTRACT_EMPTY, "No text or images extracted.")
                return True

            if chunk_rows:
                # One transaction for the whole document rather than one per
                # chunk: each commit is a network round trip, so batching here
                # is what keeps a 50-chunk file from taking 50 of them instead
                # of one.
                self._chunks_buffer.save_many(chunk_rows)

            # Record what we can infer from extraction. update_fields() only
            # touches the columns we pass, preserving the basic metadata the
            # DiscoveryProducer already wrote.
            summary_text = "\n\n".join(
                doc.page_content for doc in non_empty_docs
            ).strip()[:500]
            self._metadata_buffer.update_fields(
                job_id,
                title=path.stem,
                page_count=len(documents),
                summary=summary_text or None,
            )

            if image_count > 0:
                # Hold at the barrier: the last image to finish releases the job
                # to embedding (JobsBuffer.release_parent_if_ready). Call it once
                # now to cover the rare case where every image finished already.
                self._jobs.update_status(
                    job_id, JobStatus.ANALYZING_IMAGES.value, error_code=None, error_msg=None
                )
                self._jobs.release_parent_if_ready(job_id)
                logger.info(
                    "Extracted %s (%d text chunk(s), %d image(s) queued)",
                    path.name, len(chunk_rows), image_count,
                )
            else:
                self._jobs.update_status(
                    job_id, JobStatus.QUEUED_EMBED.value, error_code=None, error_msg=None
                )
                logger.info("Extracted %s (%d chunk(s))", path.name, len(chunk_rows))
            return True

        except ValueError as exc:  # unknown extension from the orchestrator
            self._fail(job_id, codes.ERR_EXTRACT_UNSUPPORTED, str(exc))
            return True
        except PermissionError as exc:
            self._fail(job_id, codes.ERR_EXTRACT_LOCKED_FILE, str(exc))
            return True
        except Exception as exc:  # noqa: BLE001 - record & continue the pipeline
            logger.exception("Extraction failed for %s", path)
            self._fail(job_id, codes.ERR_EXTRACT_FAILED, str(exc))
            return True

    def _enqueue_images(self, job_id: str, path: Path) -> int:
        """Write each embedded image to the scratch dir and enqueue an
        image-analysis row under the parent ``job_id``. Returns the count.

        Image extraction is best-effort: a failure here logs and yields zero
        images rather than failing the whole document, whose text is still
        valuable on its own.
        """
        try:
            extracted = self._extractor.extract_images(path)
        except Exception:  # noqa: BLE001
            logger.warning("Image extraction failed for %s; indexing text only.", path)
            return 0
        if not extracted:
            return 0

        job_dir = self._image_scratch_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        count = 0
        for image in extracted:
            image_path = job_dir / f"{image.image_index}.{image.ext}"
            try:
                image_path.write_bytes(image.data)
            except OSError:
                logger.warning("Could not write scratch image %s", image_path)
                continue
            self._extracted_images.save(
                {
                    # Stable id so a re-index overwrites rather than duplicates.
                    "image_id": f"{job_id}:{image.image_index}",
                    "job_id": job_id,
                    "image_path": str(image_path),
                    "page_number": image.page_number,
                    "image_index": image.image_index,
                    "bounding_box": image.bounding_box,
                    "status": JobStatus.QUEUED_ANALYZE_IMAGE.value,
                }
            )
            count += 1
        return count

    def _fail(self, job_id: str, error_code: str, error_msg: str) -> None:
        self._jobs.update_status(
            job_id,
            JobStatus.FAILED.value,
            error_code=error_code,
            error_msg=error_msg[:1000],
        )


class EmbeddingWorker:
    """
    Responsibility:
        Advance one job from ``queued_embed`` to ``queued_store``: embed the
        job's chunks and record the resulting vectors.

    Collaborators:
        JobsBuffer (IJobQueue); ChunksBuffer (read) & VectorBuffer (write)
        (IArtifactBuffer); EmbeddingService.

    Expected lifecycle:
        Long-lived; created by the factory and polled in a thread loop by the
        WorkerOrchestrator until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        chunks_buffer: "IArtifactBuffer",
        vector_buffer: "IArtifactBuffer",
        embedder: "EmbeddingService",
        config: "WorkerConfig",
    ) -> None:
        self._jobs = jobs
        self._chunks_buffer = chunks_buffer
        self._vector_buffer = vector_buffer
        self._embedder = embedder
        self._config = config

    def run_once(self) -> bool:
        """Process exactly one queued embedding job, if available."""
        job = self._jobs.claim_next(
            JobStatus.QUEUED_EMBED.value, JobStatus.EMBEDDING.value
        )
        if job is None:
            return False

        job_id = job["job_id"]

        try:
            rows = self._chunks_buffer.get_by_job_id(job_id)
            if not rows:
                # A job with nothing to embed is still valid: an all-decorative
                # document, or a standalone image the VLM judged non-indexable.
                # It must still reach storage so its metadata row is persisted
                # (that is what records the file as seen, for dedup) -- so
                # advance to storage rather than failing.
                self._jobs.update_status(
                    job_id, JobStatus.QUEUED_STORE.value, error_code=None, error_msg=None
                )
                logger.info("Embedded job %s (0 chunks; nothing to embed)", job_id)
                return True

            batch_size = max(1, int(self._config.embed_batch_size))
            for start in range(0, len(rows), batch_size):
                batch = rows[start : start + batch_size]
                # The EmbeddingService contract takes dicts carrying "text" and
                # an opaque "chunk_id"; we encode (image_index, chunk_index) into
                # it so the returned vectors map straight back onto the chunk rows.
                payload = [
                    {
                        "chunk_id": _encode_chunk_id(
                            row.get("image_index", -1), row["chunk_index"]
                        ),
                        "text": row["text"],
                    }
                    for row in batch
                ]
                results = self._embedder.embed(payload, job_id)
                # One transaction per embed batch (not per vector): most of the
                # batching win, with vector memory still bounded by batch size.
                vector_rows = []
                for result in results:
                    image_index, chunk_index = _decode_chunk_id(result.chunk_id)
                    vector_rows.append(
                        {
                            "job_id": job_id,
                            "image_index": image_index,
                            "chunk_index": chunk_index,
                            "vector": result.vector,
                        }
                    )
                self._vector_buffer.save_many(vector_rows)

            self._jobs.update_status(
                job_id, JobStatus.QUEUED_STORE.value, error_code=None, error_msg=None
            )
            logger.info("Embedded job %s (%d chunks)", job_id, len(rows))
            return True

        except MemoryError as exc:
            self._fail(job_id, codes.ERR_EMBED_OOM, str(exc))
            return True
        except Exception as exc:  # noqa: BLE001
            logger.exception("Embedding failed for job %s", job_id)
            self._fail(job_id, codes.ERR_EMBED_FAILED, str(exc))
            return True

    def _fail(self, job_id: str, error_code: str, error_msg: str) -> None:
        self._jobs.update_status(
            job_id,
            JobStatus.FAILED.value,
            error_code=error_code,
            error_msg=error_msg[:1000],
        )


class StorageWorker:
    """
    Responsibility:
        Advance one job from ``queued_store`` to ``done``: persist the job's
        metadata and vectors to permanent storage. Buffered data is released by
        Housekeeping once the job is ``done``.

    Collaborators:
        JobsBuffer (IJobQueue); MetadataBuffer & VectorBuffer (read)
        (IArtifactBuffer); MetadataDB; IVectorStore.

    Expected lifecycle:
        Long-lived; created by the factory and polled in a thread loop by the
        WorkerOrchestrator until shutdown.
    """

    def __init__(
        self,
        jobs: "IJobQueue",
        metadata_buffer: "IArtifactBuffer",
        chunks_buffer: "IArtifactBuffer",
        vector_buffer: "IArtifactBuffer",
        metadata_db: "MetadataDB",
        chunk_store: "ChunkStore",
        vector_store: "IVectorStore",
        config: "WorkerConfig",
    ) -> None:
        self._jobs = jobs
        self._metadata_buffer = metadata_buffer
        self._chunks_buffer = chunks_buffer
        self._vector_buffer = vector_buffer
        self._metadata_db = metadata_db
        self._chunk_store = chunk_store
        self._vector_store = vector_store
        self._config = config

    def run_once(self) -> bool:
        """Process exactly one queued storage job, if available."""
        job = self._jobs.claim_next(
            JobStatus.QUEUED_STORE.value, JobStatus.STORING.value
        )
        if job is None:
            return False

        job_id = job["job_id"]

        try:
            # Order matters: the metadata row is the FK parent of the chunk rows,
            # and the chunks table is what makes the pgvector embeddings resolvable back
            # to citable text, so both land before the vectors do.
            self._persist_metadata(job_id)
            self._persist_chunks(job_id)
            self._persist_vectors(job_id)
            self._persist_page_hashes(job_id)

            self._jobs.update_status(
                job_id, JobStatus.DONE.value, error_code=None, error_msg=None
            )
            logger.info("Stored job %s", job_id)
            return True

        except Exception as exc:  # noqa: BLE001
            logger.exception("Storage failed for job %s", job_id)
            self._fail(job_id, codes.ERR_STORE_FAILED, str(exc))
            return True

    def _persist_metadata(self, job_id: str) -> None:
        rows = self._metadata_buffer.get_by_job_id(job_id)
        if not rows:
            return
        row = rows[0]

        basic = BasicMetadata(
            path=Path(row["path"]) if row.get("path") else Path("."),
            name=row.get("name"),
            extension=row.get("extension"),
            size_bytes=row.get("size_bytes"),
            created_at=_parse_dt(row.get("created_at_file")),
            last_modified=_parse_dt(row.get("last_modified")),
        )
        inferred = InferredMetadata(
            title=row.get("title"),
            author=row.get("author"),
            page_count=row.get("page_count"),
            language=row.get("language"),
            summary=row.get("summary"),
        )
        self._metadata_db.upsert_basic(job_id, basic)
        self._metadata_db.upsert_inferred(job_id, inferred)

    def _persist_chunks(self, job_id: str) -> None:
        """Copy the job's chunks into the permanent, citable chunk store.

        Each row is keyed by the same ``chunk_vector_id`` used for the pgvector
        vector, so a search hit can be resolved back to its text. Without this the
        id is a one-way hash and the chunk text would vanish with the buffers.
        """
        rows = self._chunks_buffer.get_by_job_id(job_id)
        if not rows:
            return

        records = [
            ChunkRecord(
                vector_id=chunk_vector_id(
                    job_id, row.get("image_index", -1), row["chunk_index"]
                ),
                job_id=job_id,
                chunk_index=row["chunk_index"],
                text=row["text"],
                page_number=row.get("page_number"),
                section_title=row.get("section_title"),
                start_offset=row.get("start_offset"),
                end_offset=row.get("end_offset"),
                image_index=row.get("image_index", -1),
                source_kind=row.get("source_kind", "text"),
            )
            for row in rows
        ]
        self._chunk_store.save_many(records)

    def _persist_vectors(self, job_id: str) -> None:
        import numpy as np

        rows = self._vector_buffer.get_by_job_id(job_id)
        if not rows:
            return

        ids = np.array(
            [
                chunk_vector_id(job_id, row.get("image_index", -1), row["chunk_index"])
                for row in rows
            ],
            dtype=np.int64,
        )
        embeddings = np.array([row["vector"] for row in rows], dtype=np.float32)

        # Idempotent upsert: drop any pre-existing vectors for these ids (e.g. a
        # re-index) before adding, so PgVectorStore never raises DuplicateVectorError.
        try:
            self._vector_store.remove(ids)
        except Exception:  # noqa: BLE001 - nothing to remove on a fresh index
            pass

        self._vector_store.add(ids, embeddings)
        self._vector_store.save()

    def _persist_page_hashes(self, job_id: str) -> None:
        """Record a content hash per page, from the same buffered chunk text
        already read for _persist_chunks -- costs no extra extraction pass.

        Text-only chunks (image_index == -1) grouped by page_number, since
        those are the chunks a page's own extracted text produced; a page
        with no chunks (e.g. all-image, no extractable text) has nothing to
        hash and is simply absent from the ``pages`` table.

        This does not yet gate anything -- see MetadataDB.upsert_page_hashes
        for why skipping unaffected pages on re-index is deferred past V1.
        """
        rows = self._chunks_buffer.get_by_job_id(job_id)
        by_page: dict[int, list[str]] = {}
        for row in rows:
            page_number = row.get("page_number")
            if page_number is None or row.get("image_index", -1) != -1:
                continue
            by_page.setdefault(page_number, []).append(row["text"])

        if not by_page:
            return

        hashes = {
            page_number: hashlib.blake2b(
                "\n".join(texts).encode("utf-8"), digest_size=16
            ).hexdigest()
            for page_number, texts in by_page.items()
        }
        self._metadata_db.upsert_page_hashes(job_id, hashes)

    def _fail(self, job_id: str, error_code: str, error_msg: str) -> None:
        self._jobs.update_status(
            job_id,
            JobStatus.FAILED.value,
            error_code=error_code,
            error_msg=error_msg[:1000],
        )
