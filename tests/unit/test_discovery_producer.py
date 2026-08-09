"""
Unit tests for DiscoveryProducer's streaming behaviour -- specifically that a
first-ever scan of a folder enqueues each new file as it's discovered, rather
than buffering the whole folder in memory until the walk finishes.

Pure in-memory fakes, no database: fast and deterministic, which matters here
since the whole point is to observe *when* a side effect happens relative to
the discovery generator still being mid-walk, not just the end result.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from omnifile.config.worker import WorkerConfig
from omnifile.modules.discoverer.domain.hashing import normalize_path
from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.shared.schemas import BasicMetadata, InferredMetadata, MetadataRecord
from omnifile.modules.storage.contracts.vector_store import IVectorStore
from omnifile.modules.text_indexing.application.discovery_producer import DiscoveryProducer


class FakeJobsQueue:
    """Minimal IJobQueue: only what DiscoveryProducer actually calls."""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def save(self, record: dict) -> str:
        self.rows.setdefault(record["job_id"], {}).update(record)
        return record["job_id"]

    def claim_next(self, from_status, to_status):  # pragma: no cover - unused here
        return None

    def update_status(self, job_id: str, status: str, **kwargs) -> None:
        self.rows[job_id]["status"] = status
        self.rows[job_id].update(kwargs)

    def get_by_job_id(self, job_id: str) -> list[dict]:
        return [self.rows[job_id]] if job_id in self.rows else []

    def delete_by_job_id(self, job_id: str) -> None:
        self.rows.pop(job_id, None)

    def exists(self, file_path: str) -> bool:
        return any(r.get("file_path") == file_path for r in self.rows.values())

    def list_by_status(self, status: str) -> list[dict]:
        return [r for r in self.rows.values() if r.get("status") == status]

    def list_by_path_prefix(self, prefix: str) -> list[dict]:
        return [r for r in self.rows.values() if str(r.get("file_path", "")).startswith(prefix)]


class FakeArtifactBuffer:
    """Minimal IArtifactBuffer: metadata_buffer/chunks_buffer/vector_buffer."""

    def __init__(self) -> None:
        self.rows: dict[str, list[dict]] = {}

    def save(self, record: dict) -> str:
        self.rows.setdefault(record["job_id"], []).append(record)
        return record["job_id"]

    def get_by_job_id(self, job_id: str) -> list[dict]:
        return self.rows.get(job_id, [])

    def delete_by_job_id(self, job_id: str) -> None:
        self.rows.pop(job_id, None)


class FakeMetadataDB(MetadataDB):
    """Real (in-memory) implementation, not a stub -- seed()'s decisions
    genuinely depend on get_by_path / list_job_ids_by_path_prefix behaving
    like the real store."""

    def __init__(self) -> None:
        self.by_job: dict[str, MetadataRecord] = {}

    def upsert_basic(self, job_id, metadata) -> None:  # pragma: no cover - unused here
        pass

    def upsert_inferred(self, job_id, metadata) -> None:  # pragma: no cover - unused here
        pass

    def exists(self, job_id: str) -> bool:
        return job_id in self.by_job

    def get_by_job_id(self, job_id: str) -> MetadataRecord | None:
        return self.by_job.get(job_id)

    def delete_by_job_id(self, job_id: str) -> bool:
        return self.by_job.pop(job_id, None) is not None

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return [
            j for j, r in self.by_job.items()
            if str(r.basic.path).startswith(prefix)
        ]

    def get_by_path(self, path_normalized: str) -> MetadataRecord | None:
        for record in self.by_job.values():
            if record.path_normalized == path_normalized:
                return record
        return None

    def upsert_identity(self, job_id, path, path_normalized, content_hash) -> None:
        now = datetime.now(timezone.utc)
        existing = self.by_job.get(job_id)
        basic = existing.basic if existing else BasicMetadata(
            path=Path(path), name=None, extension=None,
            size_bytes=None, created_at=None, last_modified=None,
        )
        self.by_job[job_id] = MetadataRecord(
            job_id=job_id, basic=basic,
            inferred=existing.inferred if existing else InferredMetadata(
                title=None, author=None, page_count=None, language=None, summary=None
            ),
            created_at=existing.created_at if existing else now, updated_at=now,
            path_normalized=path_normalized, content_hash=content_hash,
        )


class _NullChunkStore(ChunkStore):
    def get_vector_ids_by_job(self, job_id):
        return []

    def delete_by_job_id(self, job_id):
        pass

    def save_many(self, records):  # pragma: no cover - unused here
        pass

    def get_by_vector_ids(self, vector_ids):  # pragma: no cover - unused here
        return []

    def get_all(self):  # pragma: no cover - unused here
        return []


class _NullVectorStore(IVectorStore):
    def add(self, ids, embeddings):  # pragma: no cover - unused here
        pass

    def remove(self, ids):
        pass

    def search(self, query_embedding, top_k=5):  # pragma: no cover - unused here
        return [], []

    def save(self) -> None:  # pragma: no cover - unused here
        pass

    def load(self) -> None:  # pragma: no cover - unused here
        pass


def _basic(path: Path) -> BasicMetadata:
    stat = path.stat()
    return BasicMetadata(
        path=path, name=path.stem, extension=path.suffix.lstrip("."),
        size_bytes=stat.st_size,
        created_at=datetime.fromtimestamp(stat.st_ctime),
        last_modified=datetime.fromtimestamp(stat.st_mtime),
    )


class _RecordingDiscoverer:
    """Wraps a real list of files; records, right before yielding each one,
    how many jobs already exist in the shared fake queue -- proving whether
    earlier files were enqueued DURING the walk or only after it finished."""

    def __init__(self, paths: list[Path], jobs: FakeJobsQueue) -> None:
        self._paths = paths
        self._jobs = jobs
        self.job_count_before_each_yield: list[int] = []

    def discover_path(self, path, recursive=True):
        for p in self._paths:
            self.job_count_before_each_yield.append(len(self._jobs.rows))
            yield _basic(p)


def _build_producer(discoverer, jobs, metadata_db, debounce=0.0):
    return DiscoveryProducer(
        discoverer, jobs, FakeArtifactBuffer(), metadata_db,
        WorkerConfig(discovery_debounce_seconds=debounce),
        chunk_store=_NullChunkStore(), vector_store=_NullVectorStore(),
    )


def test_first_scan_of_empty_root_streams_new_files_immediately(tmp_path):
    """The scenario from the design discussion: nothing indexed under this
    root yet, so no rename can possibly be found -- new files must be
    enqueued as they're discovered, not held until the whole walk finishes."""
    files = [tmp_path / f"doc{i}.txt" for i in range(4)]
    for f in files:
        f.write_text("some content", encoding="utf-8")

    jobs = FakeJobsQueue()
    metadata_db = FakeMetadataDB()  # empty: nothing indexed anywhere yet
    discoverer = _RecordingDiscoverer(files, jobs)
    producer = _build_producer(discoverer, jobs, metadata_db)

    enqueued = producer.seed(tmp_path, recursive=True)

    assert enqueued == 4
    # The key assertion: by the time the 2nd, 3rd, 4th files are even
    # requested from the generator, the PREVIOUS ones already have job rows --
    # proof they were enqueued mid-walk, not buffered until seed() returned.
    assert discoverer.job_count_before_each_yield == [0, 1, 2, 3]


def test_rescan_with_existing_content_still_buffers_for_rename_detection(tmp_path):
    """The other half of the same change: when something IS already indexed
    under this root, a new-looking file might actually be a rename, so it
    must still wait for the whole walk to finish before a decision is made --
    this must not regress just because the empty-root case now streams."""
    old_path = tmp_path / "old_name.txt"
    old_path.write_text("shared content", encoding="utf-8")

    jobs = FakeJobsQueue()
    metadata_db = FakeMetadataDB()
    # Simulate one file already indexed under this root from a previous scan.
    from omnifile.modules.discoverer.domain.hashing import compute_file_hash
    existing_hash = compute_file_hash(old_path)
    metadata_db.upsert_identity(
        job_id="existing-job-id", path=str(old_path.resolve()),
        path_normalized=normalize_path(old_path.resolve()), content_hash=existing_hash,
    )
    jobs.save({"job_id": "existing-job-id", "file_path": str(old_path.resolve()), "status": "done"})

    # The file is renamed on disk; the discoverer only sees the new name.
    new_path = tmp_path / "new_name.txt"
    old_path.rename(new_path)

    discoverer = _RecordingDiscoverer([new_path], jobs)
    producer = _build_producer(discoverer, jobs, metadata_db)

    enqueued = producer.seed(tmp_path, recursive=True)

    # A plain rename with unchanged content enqueues nothing new -- the
    # existing job_id is reused, not a fresh one minted.
    assert enqueued == 0
    assert set(jobs.rows) == {"existing-job-id"}
    assert jobs.rows["existing-job-id"]["file_path"] == str(new_path.resolve())
