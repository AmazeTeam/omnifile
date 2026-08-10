"""
Discovery producer (pipeline entry / job seeding).

Purpose:
    Bridge file discovery to the pipeline. Wraps the existing File_Discoverer:
    for each accepted file it decides whether it's new, unchanged, changed, or
    a rename of something already known, and enqueues a job accordingly.

Where it fits in the pipeline:
    The *producer* at the head of the pipeline:
        DiscoveryProducer --> JobsBuffer(queued_extract) --> ExtractionWorker --> ...

    Runs on its own thread inside TextIndexingEngine, concurrently with the stage
    workers: because File_Discoverer.discover_path is a generator, jobs for
    unchanged-path/known-changed files are enqueued as they're discovered so
    workers can begin immediately. A file with no path match is held until the
    walk finishes (see _reconcile_new_and_renamed) ONLY when a rename is
    actually possible -- i.e. something is already indexed somewhere under the
    scanned root. On a first-ever scan of a folder (the common, heaviest case)
    nothing is indexed there yet, so no rename can possibly be found; new
    files are enqueued immediately instead, same as every other branch. See
    seed()'s ``could_have_renames`` and _reconcile_new_and_renamed's docstring.

Identity model (see docs/CHANGELOG.md for the bug this replaced):
    job_id is an OPAQUE SURROGATE KEY, minted once when a file is first seen
    and never recomputed. It used to be derived from content+size+mtime,
    which meant every real edit produced a new job_id and silently orphaned
    the previous version's metadata/chunks/vectors forever. Identity now lives
    in MetadataDB, matched by normalized path; a content hash is used ONLY to
    decide whether re-indexing is needed, never to name the file.

Depends on (existing components):
    - discoverer.infrastructure.discoverer.File_Discoverer : yields BasicMetadata
    - discoverer.domain.hashing                             : content hash + path normalization
    - buffer.contracts.buffer.IJobQueue                    : JobsBuffer
    - buffer.contracts.buffer.IArtifactBuffer              : MetadataBuffer, ChunksBuffer, VectorBuffer
    - metadata_storage.contracts.chunk_store.ChunkStore    : permanent chunks
    - storage.contracts.vector_store.IVectorStore          : permanent vectors
    - modules/shared/schemas.py (JobStatus, BasicMetadata)

Called by:
    - text_indexing.application.engine.TextIndexingEngine at the start of a run.
"""
from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING
from uuid import uuid4

from omnifile.modules.shared.schemas import JobStatus
from omnifile.modules.discoverer.domain.hashing import compute_file_hash, normalize_path

if TYPE_CHECKING:
    from pathlib import Path
    from threading import Event

    from omnifile.config.worker import WorkerConfig
    from omnifile.modules.buffer.contracts.buffer import IArtifactBuffer, IImageJobQueue, IJobQueue
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
    from omnifile.modules.shared.schemas import BasicMetadata, MetadataRecord
    from omnifile.modules.discoverer.infrastructure.discoverer import File_Discoverer
    from omnifile.modules.storage.contracts.vector_store import IVectorStore
    from omnifile.modules.text_indexing.application.admission import AdmissionGate

logger = logging.getLogger(__name__)

# Files of these extensions are images in their own right (not documents to
# extract text from), so they skip straight to image analysis instead of
# queued_extract. Kept in sync with File_Discoverer's image extensions.
_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff"}


class DiscoveryProducer:
    """
    Responsibility:
        Turn discovered files into pipeline jobs -- deciding new vs. unchanged
        vs. changed vs. renamed -- and enqueue exactly the work each case needs.

    Collaborators:
        File_Discoverer (source of files + BasicMetadata); MetadataBuffer,
        JobsBuffer, ChunkStore, IVectorStore (destinations / cleanup).

    Expected lifecycle:
        Short-lived / on-demand: created and invoked by the TextIndexingEngine on
        a discovery thread for each folder the user asks to index.
    """

    def __init__(
        self,
        discoverer: "File_Discoverer",
        jobs: "IJobQueue",
        metadata_buffer: "IArtifactBuffer",
        metadata_db: "MetadataDB",
        config: "WorkerConfig",
        chunk_store: "ChunkStore",
        vector_store: "IVectorStore",
        chunks_buffer: "IArtifactBuffer | None" = None,
        vector_buffer: "IArtifactBuffer | None" = None,
        extracted_images: "IImageJobQueue | None" = None,
        gate: "AdmissionGate | None" = None,
    ) -> None:
        """
        Purpose: inject collaborators (no work here).
        Inputs: discoverer, jobs, metadata_buffer, metadata_db, config, and the
            admission gate consulted before each enqueue (optional -- absent
            means "always admit", which is what a one-shot CLI run wants).
            chunk_store/vector_store/chunks_buffer/vector_buffer/
            extracted_images are accepted for backward-compatible
            construction but are UNUSED here as of the per-page re-index
            change -- clearing stale chunks/vectors/images on a real content
            change now happens downstream, per file kind, where the
            information needed to do it correctly (per-page hashes) actually
            lives: stage_workers.ExtractionWorker for paginated documents,
            image_worker.py's standalone-image path for image files. See
            _reindex_existing's docstring and docs/CHANGELOG.md.
        Outputs: None.
        Called by: text_indexing.application.engine.TextIndexingEngine.
        """
        self._discoverer = discoverer
        self._jobs = jobs
        self._metadata_buffer = metadata_buffer
        self._metadata_db = metadata_db
        self._config = config
        self._chunk_store = chunk_store
        self._vector_store = vector_store
        self._extracted_images = extracted_images
        self._chunks_buffer = chunks_buffer
        self._vector_buffer = vector_buffer
        self._gate = gate

    def seed(
        self,
        path: "Path",
        recursive: bool = True,
        stop_event: "Event | None" = None,
    ) -> int:
        """
        Purpose:
            Discover files under ``path`` and enqueue an indexing job for each
            new or changed one. Unchanged files cost one path lookup and, if
            their stat moved without their content changing, one hash
            comparison -- never a re-index. Changed files re-index under
            their EXISTING job_id (see _reindex_existing). A file with no path
            match is either enqueued immediately as new, or held until the
            walk finishes to check whether it's a rename -- see
            ``could_have_renames`` below.
        Inputs:
            path: root folder to index.
            recursive: whether to descend into sub-folders.
            stop_event: if set mid-walk, discovery stops early (graceful shutdown).
        Outputs:
            int -- number of jobs enqueued (new + changed + renamed-and-thus-
            reindexed; a plain rename with unchanged content does not enqueue
            a job at all, since nothing needs re-processing).
        Calls: File_Discoverer, MetadataDB, IJobQueue, ChunkStore, IVectorStore.
        Called by: TextIndexingEngine (on the discovery thread).
        """
        enqueued = 0
        seen_normalized: set[str] = set()
        # Files with no existing MetadataDB row by path. Held until the walk
        # finishes ONLY if a rename is actually possible -- see
        # could_have_renames just below; when it isn't, these are enqueued
        # immediately in the loop instead of ever entering this list, so a
        # first-ever scan of a folder streams exactly like every other branch
        # rather than buffering the entire folder in memory and leaving
        # workers idle until the whole walk completes.
        unmatched: list[tuple["BasicMetadata", str, str]] = []  # (meta, normalized, content_hash)

        # A rename can only ever be found if SOMETHING is already indexed
        # somewhere under this exact root -- computed once, up front, rather
        # than re-checked per file. On a first-ever scan of a folder this is
        # empty, and stays empty for the whole walk (nothing this scan enqueues
        # can complete and become "known" before the walk itself finishes), so
        # it's safe to decide this once here rather than per file.
        could_have_renames = bool(self._metadata_db.list_job_ids_by_path_prefix(str(path)))

        for meta in self._discoverer.discover_path(path, recursive):
            if stop_event is not None and stop_event.is_set():
                logger.info("Discovery: stop requested; halting after %d job(s).", enqueued)
                break

            # Hold the walk while paused, rather than racing ahead filling the
            # queue with work nothing is allowed to claim. Re-checks stop_event
            # each tick so a stop while paused is still honoured immediately.
            while self._gate is not None and not self._gate.may_admit():
                if stop_event is not None and stop_event.is_set():
                    logger.info(
                        "Discovery: stop requested while paused; halting after %d job(s).",
                        enqueued,
                    )
                    return enqueued
                self._gate.wait_until_open(self._config.poll_interval_seconds)

            file_path = str(meta.path)

            try:
                path_normalized = normalize_path(meta.path)
            except Exception:  # pragma: no cover - defensive; unreadable file
                logger.exception("Discovery: could not normalize path for %s", file_path)
                continue
            seen_normalized.add(path_normalized)

            # Debounce: a file modified within the last few seconds may still
            # be mid-write (an editor's atomic save is create-temp + rename,
            # but a plain in-place overwrite can still be in progress). Leave
            # it for the next scan rather than risk hashing/indexing a
            # half-written version -- cheap to defer, expensive to get wrong.
            if self._recently_modified(meta):
                continue

            try:
                existing = self._metadata_db.get_by_path(path_normalized)
            except Exception:  # pragma: no cover - defensive; store hiccup
                logger.exception("Discovery: path lookup failed for %s", file_path)
                continue

            if existing is None:
                # Not known by this path. Could be genuinely new, or the
                # file that used to live at some OTHER known path that has
                # since vanished (a rename).
                try:
                    content_hash = compute_file_hash(meta.path)
                except Exception:  # pragma: no cover - defensive; unreadable file
                    logger.exception("Discovery: could not hash %s", file_path)
                    continue

                if not could_have_renames:
                    # Nothing indexed anywhere under this root -- a rename
                    # match is structurally impossible, so there is nothing to
                    # wait for the walk to finish for. Stream it immediately,
                    # exactly like every other branch.
                    self._enqueue_new(uuid4().hex, meta, path_normalized, content_hash)
                    enqueued += 1
                    continue

                # A rename IS possible somewhere under this root -- held until
                # the walk finishes so _reconcile_new_and_renamed can tell a
                # rename apart from an unrelated new file. See that method's
                # docstring.
                unmatched.append((meta, path_normalized, content_hash))
                continue

            # Known path: unchanged, touched-but-identical, or really changed.
            if meta.size_bytes == existing.basic.size_bytes and not _mtime_changed(
                meta.last_modified, existing.basic.last_modified
            ):
                continue  # nothing moved; zero additional cost

            try:
                content_hash = compute_file_hash(meta.path)
            except Exception:  # pragma: no cover - defensive; unreadable file
                logger.exception("Discovery: could not hash %s", file_path)
                continue

            if content_hash == existing.content_hash:
                # Stat moved (touch, a tool that preserves-then-restores
                # timestamps, etc.) but the bytes didn't -- record the new
                # stat so the NEXT scan can fast-skip on it too, but do
                # nothing else.
                self._metadata_db.update_stat(job_id=existing.job_id, size_bytes=meta.size_bytes,
                                               last_modified=meta.last_modified)
                continue

            # Real content change: re-index under the SAME job_id.
            self._reindex_existing(existing.job_id, meta, path_normalized, content_hash)
            enqueued += 1

        enqueued += self._reconcile_new_and_renamed(path, seen_normalized, unmatched)

        logger.info("Discovery: enqueued %d job(s) under %s", enqueued, path)
        return enqueued

    def _recently_modified(self, meta: "BasicMetadata") -> bool:
        window = getattr(self._config, "discovery_debounce_seconds", 0.0)
        if window <= 0 or meta.last_modified is None:
            return False
        age = time.time() - meta.last_modified.timestamp()
        return 0 <= age < window

    def _reconcile_new_and_renamed(
        self,
        root: "Path",
        seen_normalized: set[str],
        unmatched: list[tuple["BasicMetadata", str, str]],
    ) -> int:
        """
        Purpose:
            Resolve every file this scan couldn't match by path into either a
            RENAME of a file already known somewhere under ``root`` (same
            content_hash, path missing from this scan) or a genuinely NEW
            file, and enqueue accordingly.
        Why this can't be streamed like the rest of seed():
            Telling "renamed" apart from "new" requires knowing BOTH which
            previously-known paths went missing this scan AND which files
            showed up with no path match -- and the first half of that isn't
            known until the walk under ``root`` has finished. Only reached at
            all when seed()'s ``could_have_renames`` was true (something is
            already indexed under this root); a first-ever scan of a folder
            never calls this with anything to do, since every new file was
            already enqueued immediately in the loop. Buffering only the
            unmatched files, in the cases where this does run, keeps it cheap
            without requiring two full passes over the filesystem.
        Inputs:
            root: the folder this seed() call walked.
            seen_normalized: every normalized path actually observed this scan.
            unmatched: files with no existing row at their current path.
        Outputs:
            int -- jobs enqueued from this reconciliation (new files, and
            renamed files whose content also changed in the same beat --
            a plain rename with unchanged content enqueues nothing).
        """
        if not unmatched:
            return 0

        # "Missing" candidates: known under this root, but not seen this scan.
        # A job still in flight from earlier in this same run is excluded --
        # discovery doesn't have to have finished this run to fold a rename in.
        missing_by_hash: dict[str, "MetadataRecord"] = {}
        for job_id in self._metadata_db.list_job_ids_by_path_prefix(str(root)):
            record = self._metadata_db.get_by_job_id(job_id)
            if record is None or not record.content_hash:
                continue
            if record.path_normalized in seen_normalized:
                continue
            # First match wins if multiple missing files share a content hash
            # (e.g. several copies of a boilerplate template, one of which
            # moved) -- an acknowledged, accepted ambiguity for V1 rather than
            # a guess dressed up as certainty; see docs/CHANGELOG.md.
            missing_by_hash.setdefault(record.content_hash, record)

        enqueued = 0
        for meta, path_normalized, content_hash in unmatched:
            renamed_from = missing_by_hash.pop(content_hash, None) if missing_by_hash else None

            if renamed_from is not None:
                self._apply_rename(renamed_from.job_id, str(meta.path))
                continue

            job_id = uuid4().hex
            self._enqueue_new(job_id, meta, path_normalized, content_hash)
            enqueued += 1

        return enqueued

    def _apply_rename(self, job_id: str, new_path: str) -> None:
        """Same logical file, new path: update identity + citations, touch
        nothing content-derived (chunks/vectors are keyed by job_id, not
        path, so they need no changes at all)."""
        self._metadata_db.update_path(job_id, new_path)
        job_rows = self._jobs.get_by_job_id(job_id)
        if job_rows:
            # Preserve whatever status the job is currently in -- update_status
            # both sets the status column AND merges extra kwargs, so passing
            # the status back unchanged updates only file_path.
            self._jobs.update_status(job_id, job_rows[0]["status"], file_path=new_path)
        logger.info("Discovery: %s is a rename onto job %s.", new_path, job_id)

    def _reindex_existing(
        self, job_id: str, meta: "BasicMetadata", path_normalized: str, content_hash: str
    ) -> None:
        """Content actually changed under an already-known job_id: update
        identity and reset the job to the front of the pipeline -- except
        the metadata row (and therefore every citation ever issued against
        this job_id) survives.

        Deliberately does NOT clear chunks/vectors/images itself anymore.
        That responsibility moved downstream:
          - Multi-page documents: ExtractionWorker.run_once (stage_workers.py)
            clears only the PAGES that actually changed, comparing freshly
            extracted per-page hashes against MetadataDB.get_page_hashes --
            information only extraction has, not discovery. See
            docs/CHANGELOG.md for why whole-job clearing here was replaced.
          - Standalone image files (meta.extension in _IMAGE_EXTENSIONS,
            which skip ExtractionWorker entirely): image_worker.py's
            standalone-image path clears its own single row before
            re-analyzing, for the same ON-CONFLICT-DO-NOTHING reason that
            used to require a clear here.
        """
        self._metadata_db.upsert_identity(
            job_id=job_id, path=str(meta.path),
            path_normalized=path_normalized, content_hash=content_hash,
        )

        initial_status = (
            JobStatus.QUEUED_ANALYZE_IMAGE.value
            if meta.extension in _IMAGE_EXTENSIONS
            else JobStatus.QUEUED_EXTRACT.value
        )
        # update_status, NOT save(): save() is INSERT ... ON CONFLICT DO
        # NOTHING, a true no-op against a job_id that already has a row (see
        # JobsBuffer.save's own docstring) -- it would silently leave a
        # 'done' job sitting at 'done' forever instead of re-running it.
        self._jobs.update_status(
            job_id, initial_status, error_code=None, error_msg=None, retry_count=0,
        )
        self._metadata_buffer.save(self._basic_row(job_id, meta))
        logger.info("Discovery: %s changed; re-indexing job %s.", meta.path, job_id)

    def _enqueue_new(
        self, job_id: str, meta: "BasicMetadata", path_normalized: str, content_hash: str
    ) -> None:
        """A file with no prior record at all: identical to the old
        first-time-index path, plus writing the new identity columns."""
        file_path = str(meta.path)
        self._metadata_db.upsert_identity(
            job_id=job_id, path=file_path,
            path_normalized=path_normalized, content_hash=content_hash,
        )

        initial_status = (
            JobStatus.QUEUED_ANALYZE_IMAGE.value
            if meta.extension in _IMAGE_EXTENSIONS
            else JobStatus.QUEUED_EXTRACT.value
        )
        # Enqueue the job FIRST: the metadata_buffer row carries a foreign key
        # to jobs(job_id), so the parent row must exist before we write the
        # child.
        self._jobs.save(
            {
                "job_id": job_id,
                "file_path": file_path,
                "status": initial_status,
            }
        )
        self._metadata_buffer.save(self._basic_row(job_id, meta))

    @staticmethod
    def _basic_row(job_id: str, meta: "BasicMetadata") -> dict:
        """Map BasicMetadata onto the metadata_buffer's basic columns."""
        return {
            "job_id": job_id,
            "path": str(meta.path),
            "name": meta.name,
            "extension": meta.extension,
            "size_bytes": meta.size_bytes,
            "created_at_file": meta.created_at.isoformat() if meta.created_at else None,
            "last_modified": meta.last_modified.isoformat() if meta.last_modified else None,
        }


def _mtime_changed(current, stored, tolerance_s: float = 1.0) -> bool:
    """True if ``current``/``stored`` mtimes disagree by more than a second.

    Not a plain ``==``: ``current`` comes fresh from ``os.stat`` (naive,
    local time), ``stored`` comes back from PostgreSQL's TIMESTAMPTZ (aware,
    and possibly rounded to a different sub-second precision) -- exact
    equality between the two would almost never hold even when nothing
    changed, silently defeating the whole point of this fast path.
    ``datetime.timestamp()`` is well-defined for both naive and aware
    datetimes and gives a comparable POSIX-seconds value either way.
    """
    if current is None or stored is None:
        return current is not stored
    return abs(current.timestamp() - stored.timestamp()) > tolerance_s
