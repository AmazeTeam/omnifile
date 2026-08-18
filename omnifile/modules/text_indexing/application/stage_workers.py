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
    from omnifile.modules.text_indexing.domain.run_budget import RunBudget
    from omnifile.config.omni import OmniPricingConfig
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
    from omnifile.modules.licensing.contracts.license_store import LicenseStore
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


def _ensure_omni_reserved(
    license_store: "LicenseStore | None",
    pricing: "OmniPricingConfig | None",
    chunks_buffer: "IArtifactBuffer",
    job_id: str,
) -> bool:
    """Charge this job's Omni cost against the balance, iff a LicenseStore is
    wired in. Returns True when it's fine to proceed (no license_store --
    metering disabled, same as every other optional collaborator in this
    module; cost is 0 -- nothing to charge; or the reservation succeeded),
    False when the balance can't cover it.

    Idempotent (LicenseStore.ensure_reserved), so calling this at the top of
    BOTH EmbeddingWorker.run_once and StorageWorker.run_once is cheap and
    correct: whichever one runs first does the real reservation, the other
    finds the existing omni_usage row and no-ops. This is what makes a
    storage-stage retry (which resumes at QUEUED_STORE, skipping
    EmbeddingWorker entirely -- see error_policies._STAGE_REQUEUE) safe even
    after a prior storage failure refunded the charge.

    Cost is computed from what's actually in chunks_buffer right now -- on a
    re-index that only touched some pages, that's already just the new/
    changed work (see ExtractionWorker.run_once's page-skip machinery), so
    unchanged content is never re-charged (task §8).
    """
    if license_store is None:
        return True

    from omnifile.modules.licensing.domain.omni_cost import calculate_omni_cost

    rows = chunks_buffer.get_by_job_id(job_id)
    text_chunks = sum(1 for r in rows if r.get("image_index", -1) == -1)
    image_count = len({r["image_index"] for r in rows if r.get("image_index", -1) >= 0})
    cost = calculate_omni_cost(text_chunks, image_count, pricing)
    if cost == 0:
        return True
    return license_store.ensure_reserved(job_id, text_chunks, image_count, cost)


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
        vector_buffer: "IArtifactBuffer | None" = None,
        chunk_store: "ChunkStore | None" = None,
        vector_store: "IVectorStore | None" = None,
        metadata_db: "MetadataDB | None" = None,
        vlm_budget: "RunBudget | None" = None,
    ) -> None:
        self._jobs = jobs
        self._chunks_buffer = chunks_buffer
        self._metadata_buffer = metadata_buffer
        self._extracted_images = extracted_images
        self._extractor = extractor
        self._chunker = chunker
        self._config = config
        self._image_scratch_dir = Path(image_scratch_dir)
        # Optional so existing callers (tests wiring this worker directly)
        # keep working unbounded; the factory always supplies one.
        self._vlm_budget = vlm_budget
        # The four dependencies below exist for exactly one purpose: skipping
        # re-processing of pages whose content hasn't changed on a re-index
        # (see run_once). All optional so a caller that never re-indexes under
        # a reused job_id (e.g. a from-scratch test) can omit them -- doing so
        # just means every re-index falls back to full-document reprocessing,
        # the same behaviour this worker always had before. See docs/CHANGELOG.md.
        self._vector_buffer = vector_buffer
        self._chunk_store = chunk_store
        self._vector_store = vector_store
        self._metadata_db = metadata_db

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

        # Page-skip machinery is optional (see __init__): only attempt it when
        # every dependency it needs is actually wired in. Missing any of them
        # falls back to full-document reprocessing every time -- the same
        # behaviour this worker always had -- rather than partially applying
        # the optimization against incomplete information.
        page_skip_enabled = (
            self._chunk_store is not None
            and self._vector_store is not None
            and self._vector_buffer is not None
            and self._metadata_db is not None
        )

        try:
            # Transient staging buffers are cleared for the WHOLE job here,
            # unconditionally -- not page-scoped. Discovery no longer clears
            # them before re-enqueuing a changed file (that responsibility
            # moved here, see discovery_producer.DiscoveryProducer), so any
            # rows left over from a previous completed run for this job_id
            # (not yet swept by housekeeping's retention window) must be
            # cleared before this run writes its own -- otherwise a stale
            # leftover row for an unchanged page could get re-embedded and
            # re-persisted by EmbeddingWorker/StorageWorker downstream, both
            # of which just process "whatever is currently in the buffer".
            self._chunks_buffer.delete_by_job_id(job_id)
            if self._vector_buffer is not None:
                self._vector_buffer.delete_by_job_id(job_id)

            documents = self._extractor.extract(path)
            non_empty_docs = [doc for doc in documents if doc.page_content]

            stored_hashes = self._metadata_db.get_page_hashes(job_id) if page_skip_enabled else {}
            next_index = (
                self._chunk_store.get_max_chunk_index(job_id) + 1 if page_skip_enabled else 0
            )

            # Chunk each page/slide separately (not one joined string) so a
            # chunk never straddles a page boundary and can be attributed to
            # the page/slide it actually came from. DOCX/TXT extraction yields
            # exactly one "page" (the whole file), so this degrades to the old
            # joined-text behaviour for those formats. Text chunks default to
            # image_index = -1 / source_kind = 'text' in the buffer.
            #
            # A page is only ever skipped when page_skip_enabled AND it has a
            # real page_number (DOCX/TXT/CSV/MD extraction reports none, so
            # those always fully reprocess -- correct, since there's only ever
            # one "page" for those formats anyway) AND its freshly-chunked
            # content hashes identically to what's already stored for it.
            # Hashing happens on the CHUNKED, rejoined text -- not the raw
            # extracted page text -- because that is what StorageWorker's own
            # _persist_page_hashes hashes when it writes the stored value;
            # comparing against a hash computed a different way would never
            # match even when nothing changed. This does mean every page is
            # chunked every run regardless of whether it changed (cheap, local
            # text splitting, no VLM/embedding cost) -- only the DECISION to
            # keep vs. discard the result, and to touch images, depends on
            # the comparison.
            chunk_rows = []
            unchanged_pages: set[int] = set()
            changed_pages: set[int] = set()
            seen_pages: set[int] = set()
            # DOCX/TXT/CSV/MD extraction reports no page_number at all (one
            # Document = the whole file -- confirmed by ExtractionOrchestrator/
            # the per-format extractors), so none of the per-page machinery
            # above applies to them: there IS no page to hash-compare or
            # page-scope a clear by. They always fully reprocess, exactly as
            # before this change -- but "reprocess" still needs a clear first
            # on a real re-index, or a shorter new version leaves the old
            # version's excess chunks stale (same upsert-gap reasoning as
            for doc in non_empty_docs:
                page_number = doc.metadata.get("page") or doc.metadata.get("slide")
                if page_number is not None:
                    seen_pages.add(page_number)

                page_chunks = list(self._chunker.chunk(doc.page_content, job_id))

                if page_skip_enabled and page_number is not None:
                    page_hash = hashlib.blake2b(
                        "\n".join(c.text for c in page_chunks).encode("utf-8"),
                        digest_size=16,
                    ).hexdigest()
                    if stored_hashes.get(page_number) == page_hash:
                        unchanged_pages.add(page_number)
                        continue  # leave this page's chunks/vectors/images untouched

                if page_number is not None:
                    changed_pages.add(page_number)
                # The old version of this page (or, for a page-less format, of
                # this whole job) is NOT deleted here any more. Extraction is
                # several stages away from the commit -- embedding, the image
                # fan-in barrier, then storage -- and deleting now meant a
                # failure anywhere in between left the document with neither
                # its old version nor its new one. StorageWorker replaces it at
                # the moment the new rows are written instead; see
                # StorageWorker._replace_previous_version.

                for chunk in page_chunks:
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

            # A page that existed on the last successful index but is absent
            # from this extraction (the document got shorter) has nothing in
            # non_empty_docs to compare against -- its old chunks/vectors/
            # images would otherwise be orphaned forever. Clear them and drop
            # their now-meaningless stored hash.
            stale_pages = set(stored_hashes) - seen_pages if page_skip_enabled else set()
            for page_number in stale_pages:
                self._clear_page(job_id, page_number)
            if stale_pages:
                self._metadata_db.delete_page_hashes(job_id, list(stale_pages))

            # Embedded images become their own analysis jobs; the document then
            # waits on them at the barrier before it can embed/store. Done
            # after chunking so unchanged_pages is known: images on an
            # unchanged page are left exactly as they are (not cleared, not
            # re-queued, not re-sent to the VLM) -- only images on a
            # changed/first-seen page are (re-)registered. A scanned PDF with
            # no text (non_empty_docs empty) still enqueues its images.
            image_count = self._enqueue_images(job_id, path, skip_pages=unchanged_pages)

            # A file with neither text nor images has nothing to index --
            # UNLESS every page was simply unchanged (a re-index that found
            # nothing to do is not the same as an empty file).
            if not chunk_rows and image_count == 0 and not unchanged_pages:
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

    def _enqueue_images(
        self, job_id: str, path: Path, skip_pages: "set[int] | None" = None
    ) -> int:
        """Write each embedded image to the scratch dir and enqueue an
        image-analysis row under the parent ``job_id``. Returns the count of
        images actually (re-)enqueued this run.

        ``skip_pages`` -- images belonging to a page found unchanged this run
        are left completely alone: not deleted, not re-registered, not
        re-sent to the VLM. Their existing terminal status and stored
        caption/OCR text stay exactly as they are.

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

        skip_pages = skip_pages or set()

        # Bound the expensive part of the run. Every image below becomes its own
        # vision-model call, and nothing previously limited how many a single
        # run could schedule. Claimed up front for the whole document so the
        # count is taken once rather than raced per image across worker threads.
        wanted = sum(1 for i in extracted if i.page_number not in skip_pages)
        allowed = self._vlm_budget.take(wanted) if self._vlm_budget else wanted
        if allowed < wanted:
            logger.warning(
                "Image budget reached: analysing %d of %d image(s) in %s. "
                "The document's text is still fully indexed.",
                allowed, wanted, path.name,
            )
        if allowed <= 0:
            return 0

        job_dir = self._image_scratch_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        # extract_images() numbers images from scratch every call, purely for
        # dedup WITHIN that call -- it has no idea what's already stored for
        # this job_id. On a page-scoped re-index, an untouched page's OLD rows
        # are still sitting there (deliberately not cleared), so reusing the
        # raw recount could reassign an in-use index to an unrelated new
        # image and collide on image_id (silently dropped by
        # ON CONFLICT DO NOTHING -- the exact bug this renumbering prevents).
        # Numbering upward from the current max makes that impossible; see
        # IImageJobQueue.get_max_image_index. Degrades to the original
        # 0-based numbering on a first-time index (nothing stored yet).
        next_index = self._extracted_images.get_max_image_index(job_id) + 1

        count = 0
        for image in extracted:
            if image.page_number in skip_pages:
                continue
            image_index = next_index
            next_index += 1
            image_path = job_dir / f"{image_index}.{image.ext}"
            try:
                image_path.write_bytes(image.data)
            except OSError:
                logger.warning("Could not write scratch image %s", image_path)
                continue
            self._extracted_images.save(
                {
                    # image_index is always freshly numbered above and never
                    # collides with an existing row (see get_max_image_index),
                    # so this insert is always for a genuinely new id -- never
                    # a re-index case relying on ON CONFLICT DO NOTHING (which
                    # is a silent no-op, not an overwrite).
                    "image_id": f"{job_id}:{image_index}",
                    "job_id": job_id,
                    "image_path": str(image_path),
                    "page_number": image.page_number,
                    "image_index": image_index,
                    "bounding_box": image.bounding_box,
                    "status": JobStatus.QUEUED_ANALYZE_IMAGE.value,
                }
            )
            count += 1
            if count >= allowed:
                break
        return count

    def _clear_whole_job(self, job_id: str) -> None:
        """Same idea as _clear_page, but for formats with no page concept at
        all (DOCX/TXT/CSV/MD -- one Document, page_number always None): the
        entire job's chunks/vectors/images are cleared before the single
        "page" is reprocessed. Safe to call even on a first-time index
        (deletes against an empty result set); only called when
        page_skip_enabled, so chunk_store/vector_store are guaranteed present.
        """
        import numpy as np

        vector_ids = self._chunk_store.get_vector_ids_by_job(job_id)
        if vector_ids:
            self._vector_store.remove(np.asarray(vector_ids, dtype=np.int64))
        self._chunk_store.delete_by_job_id(job_id)
        self._extracted_images.delete_by_job_id(job_id)

    def _clear_page(self, job_id: str, page_number: int) -> None:
        """Delete every permanent chunk/vector/image belonging to exactly
        this page of this job, before it's reprocessed (page found changed)
        or because it's gone entirely (page found stale -- deleted from the
        document). Only called when page_skip_enabled, i.e. chunk_store/
        vector_store are actually wired in.

        Only the PERMANENT stores need this: chunks_buffer/vector_buffer
        (transient) were already fully cleared for the whole job at the top
        of run_once, so they can't hold anything for this page yet.
        """
        import numpy as np

        vector_ids = self._chunk_store.get_vector_ids_by_job_and_page(job_id, page_number)
        if vector_ids:
            self._vector_store.remove(np.asarray(vector_ids, dtype=np.int64))
        self._chunk_store.delete_by_job_id_and_page(job_id, page_number)
        self._extracted_images.delete_by_job_id_and_page(job_id, page_number)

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
        license_store: "LicenseStore | None" = None,
        pricing: "OmniPricingConfig | None" = None,
    ) -> None:
        self._jobs = jobs
        self._chunks_buffer = chunks_buffer
        self._vector_buffer = vector_buffer
        self._embedder = embedder
        self._config = config
        # Optional, like every other collaborator here: omitted means Omni
        # metering is disabled entirely (e.g. direct unit-test construction),
        # matching ExtractionWorker's own optional-collaborator convention.
        # See docs/task - omni accounting.md.
        self._license_store = license_store
        self._pricing = pricing

    def set_embedder(self, embedder: "EmbeddingService") -> None:
        """Swap the embedder this worker's already-running threads use.

        Same GIL-atomic reasoning as ``ImageWorker.set_vision_client`` --
        see that method's docstring.
        """
        self._embedder = embedder

    def run_once(self) -> bool:
        """Process exactly one queued embedding job, if available."""
        job = self._jobs.claim_next(
            JobStatus.QUEUED_EMBED.value, JobStatus.EMBEDDING.value
        )
        if job is None:
            return False

        job_id = job["job_id"]

        try:
            # Chunk/image counts (and thus Omni cost) are fully known now --
            # this is the first point every job type (barrier-released
            # documents AND standalone images) converges with its final
            # chunks_buffer contents. Gate here, before any embedding work is
            # spent, so a rejected file never partially indexes (task §5).
            if not _ensure_omni_reserved(
                self._license_store, self._pricing, self._chunks_buffer, job_id
            ):
                self._fail(
                    job_id,
                    codes.ERR_INSUFFICIENT_OMNI_ALLOWANCE,
                    "Insufficient Omni allowance.",
                )
                return True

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
        # Refund before marking failed: an embedding-stage failure re-enters
        # at QUEUED_EMBED on retry (error_policies._STAGE_REQUEUE), which
        # re-charges from scratch via _ensure_omni_reserved -- so a stale
        # charge must never survive a failed attempt (task §6/§8). No-op if
        # this job was never charged (e.g. it failed at the allowance check
        # itself, or license_store is None).
        if self._license_store is not None:
            self._license_store.refund(job_id)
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
        license_store: "LicenseStore | None" = None,
        pricing: "OmniPricingConfig | None" = None,
    ) -> None:
        self._jobs = jobs
        self._metadata_buffer = metadata_buffer
        self._chunks_buffer = chunks_buffer
        self._vector_buffer = vector_buffer
        self._metadata_db = metadata_db
        self._chunk_store = chunk_store
        self._vector_store = vector_store
        self._config = config
        # Optional, same convention as EmbeddingWorker above -- see
        # docs/task - omni accounting.md.
        self._license_store = license_store
        self._pricing = pricing

    def set_vector_store(self, vector_store: "IVectorStore") -> None:
        """Swap the vector store this worker's already-running threads use.

        Same GIL-atomic reasoning as ``EmbeddingWorker.set_embedder`` /
        ``ImageWorker.set_vision_client``. Exists because an embedding-model
        change (see /settings/embedding) also swaps the embedder -- without
        this, StorageWorker would keep writing new-dimension vectors into
        the *old* PgVectorStore instance, which still has the old dimension
        cached (even though the underlying table's column was already
        widened), and every write would fail with a dimension mismatch.
        """
        self._vector_store = vector_store

    def run_once(self) -> bool:
        """Process exactly one queued storage job, if available."""
        job = self._jobs.claim_next(
            JobStatus.QUEUED_STORE.value, JobStatus.STORING.value
        )
        if job is None:
            return False

        job_id = job["job_id"]

        try:
            # Idempotent re-assertion of the same gate EmbeddingWorker
            # already passed: a no-op when the omni_usage row from that
            # earlier reservation still exists, but load-bearing when a
            # PRIOR storage-stage failure refunded it -- a storage retry
            # resumes here directly (error_policies._STAGE_REQUEUE), never
            # back through EmbeddingWorker, so this is the only chance to
            # re-charge before persisting (task §5/§6).
            if not _ensure_omni_reserved(
                self._license_store, self._pricing, self._chunks_buffer, job_id
            ):
                self._fail(
                    job_id,
                    codes.ERR_INSUFFICIENT_OMNI_ALLOWANCE,
                    "Insufficient Omni allowance.",
                )
                return True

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

        # Replace the previous version HERE, at the commit, rather than back in
        # extraction. Extraction used to delete a changed page's permanent
        # chunks/vectors as soon as it re-read the page, leaving a window --
        # embedding, the image fan-in barrier, then storage -- in which a
        # failure or a killed process meant the old version was already gone
        # and the new one never arrived. A previously searchable document
        # became silently unsearchable. Now nothing is destroyed until its
        # replacement is in hand and about to be written.
        self._replace_previous_version(job_id, rows)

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

    def _replace_previous_version(self, job_id: str, rows: list) -> None:
        """Delete exactly the prior data this commit supersedes.

        Scoped to what is being rewritten, which is what keeps the page-skip
        optimization intact: an unchanged page is absent from ``rows`` (it was
        never re-extracted), so its stored chunks must survive untouched. Pages
        that vanished from the document entirely are still cleared during
        extraction -- that content no longer exists in the source, so removing
        it early cannot lose anything a later failure would have preserved.

        Image-derived chunks ride along automatically: they share the parent's
        job_id and carry the page they were extracted from, so replacing a page
        replaces its images' text too.
        """
        pages = {row.get("page_number") for row in rows}
        if None in pages:
            # A format with no page concept (TXT/DOCX/MD/CSV): the whole job is
            # rewritten wholesale, so the whole job is what gets replaced.
            self._delete_permanent(self._chunk_store.get_vector_ids_by_job(job_id))
            self._chunk_store.delete_by_job_id(job_id)
            return

        for page_number in pages:
            vector_ids = self._chunk_store.get_vector_ids_by_job_and_page(
                job_id, page_number
            )
            self._delete_permanent(vector_ids)
            self._chunk_store.delete_by_job_id_and_page(job_id, page_number)

    def _delete_permanent(self, vector_ids: list) -> None:
        if not vector_ids:
            return
        import numpy as np

        self._vector_store.remove(np.asarray(vector_ids, dtype=np.int64))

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
        # A job that never reaches DONE must never keep a permanent charge --
        # refund so a subsequent storage-stage retry re-reserves via the
        # ensure_reserved call at the top of run_once (task §6). No-op if
        # this job was never charged.
        if self._license_store is not None:
            self._license_store.refund(job_id)
        self._jobs.update_status(
            job_id,
            JobStatus.FAILED.value,
            error_code=error_code,
            error_msg=error_msg[:1000],
        )
