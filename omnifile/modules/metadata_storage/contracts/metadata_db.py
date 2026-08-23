from abc import ABC, abstractmethod
from typing import List, Optional

from omnifile.modules.shared.schemas import (
    BasicMetadata,
    FilterClause,
    InferredMetadata,
    MetadataRecord,
)


class MetadataDB(ABC):
    """Permanent metadata database keyed by indexing job_id."""

    @abstractmethod
    def upsert_basic(self, job_id: str, metadata: BasicMetadata) -> None:
        """Insert or update filesystem-derived metadata for a job."""
        pass

    @abstractmethod
    def upsert_inferred(self, job_id: str, metadata: InferredMetadata) -> None:
        """Insert or update content-derived metadata for a job."""
        pass

    @abstractmethod
    def exists(self, job_id: str) -> bool:
        """True if metadata for this job_id is already persisted."""
        pass

    @abstractmethod
    def get_by_job_id(self, job_id: str) -> Optional[MetadataRecord]:
        """Return the combined metadata record for a job, or None if missing."""
        pass

    @abstractmethod
    def delete_by_job_id(self, job_id: str) -> bool:
        """Delete metadata for a job. Returns True if a row was removed."""
        pass

    @abstractmethod
    def list_job_ids_by_path_prefix(self, prefix: str) -> List[str]:
        """job_ids for every file whose path starts with ``prefix``.

        Supports Library's "remove folder" -- there is no first-class folder/
        source concept in this store (paths are flat), so removing everything
        under a folder means resolving its job_ids here first, then deleting
        each one from every store that holds a copy (see apps/api's caller).
        """
        pass

    def list_job_ids_matching(self, filters: List[FilterClause]) -> List[str]:
        """job_ids for every file matching ALL given pre-fusion FilterClauses
        (AND across clauses) -- extension, size, dates, folder -- see
        retrieval/domain/filter_registry.py for the closed vocabulary of
        which fields these can be and how each maps to a real column.

        Supports Search's extensible filter system: every one of these
        fields is known per-file at index time and stored permanently on the
        metadata row, so this resolves BEFORE retrieval/fusion runs, the same
        shape as ``list_job_ids_by_path_prefix``. Replaces the earlier
        file-type-only ``list_job_ids_by_extensions`` -- extension is now
        just one more clause this generic method handles.

        Concrete default returns ``[]``, like ``get_by_path``: the many
        lightweight test fakes across the suite (organization agent,
        generation, discovery, etc.) that subclass this ABC for unrelated
        reasons don't need to implement a filter they never exercise --
        worst case for them is "matches nothing", never a correctness issue
        for what they do test. Postgres overrides this for real behaviour.
        """
        return []

    def get_many_by_job_ids(self, job_ids: List[str]) -> List[MetadataRecord]:
        """Records for many jobs in as few round trips as the backend allows.

        Exists because the caller that needed it was doing
        ``list_job_ids_by_path_prefix`` followed by ``get_by_job_id`` in a loop
        -- one query per file, against a shared 10-connection pool. That N+1 is
        the same shape as the one that previously exhausted the pool and took
        the backend down (see CLAUDE.md); the organization agent now profiles
        thousands of files at a time, which is where it stops being merely slow.

        Concrete default loops over ``get_by_job_id``, matching ``update_path``
        and friends, so existing fakes stay valid without implementing it -- at
        the cost of being exactly the N+1 this replaces, which is fine for a
        fake holding a dict.
        """
        records = []
        for job_id in job_ids:
            record = self.get_by_job_id(job_id)
            if record is not None:
                records.append(record)
        return records

    def count_by_path_prefixes(self, prefixes: List[str]) -> dict:
        """How many indexed files sit under each prefix: ``{prefix: count}``.

        Library shows a per-folder document count, and the only correct source
        for it is this table -- the permanent index. The transient jobs buffer
        cannot answer it: it is global (not per folder) and housekeeping prunes
        it, so a fully-indexed folder eventually reports zero.

        Concrete, not abstract, and defined in terms of the method above: it is
        derivable from a port every implementation already has, so making it
        abstract would break each one to add nothing. Adapters that can count
        without materialising the ids should override it -- Postgres does, in
        one round trip, because the caller wants every folder's count at once
        and a query per folder is the N+1 shape that has already exhausted the
        connection pool once here (see CLAUDE.md on /index/status).
        """
        return {
            prefix: len(self.list_job_ids_by_path_prefix(prefix))
            for prefix in prefixes
        }

    def count_files(self) -> int:
        """How many files are permanently indexed.

        Answers "is there anything to search?" -- which the job queue cannot,
        because it is transient: housekeeping prunes completed jobs after their
        retention window, so a fully-indexed corpus reports zero jobs. Only the
        permanent store knows.

        Concrete default (like ``update_path``) so lightweight test fakes need
        not implement it.
        """
        return 0
    def get_by_path(self, path_normalized: str) -> Optional[MetadataRecord]:
        """Look up a record by its normalized path -- the primary way discovery
        answers "do I already know about this file" now that job_id no longer
        encodes anything derived from the file itself (see hashing.py).

        Concrete default returns None (never found), matching ``update_path``'s
        no-op default: a lightweight test fake that doesn't care about identity
        matching stays valid without implementing this, at the cost of every
        file it sees looking "new" -- correct for tests that aren't exercising
        rename/change detection, and never silently wrong (worst case is more
        re-indexing, not stale data).
        """
        return None

    def update_stat(self, job_id: str, size_bytes: int, last_modified) -> None:
        """Cheap update of just size/mtime, for the common case where those
        moved (e.g. a save with no real edit, or a tool that touches files)
        but the content hash didn't -- so nothing downstream needs to change,
        only what the next scan compares against.

        Concrete no-op default, like ``update_path``: skipping this persist
        only means the next scan re-hashes a file it could have fast-skipped,
        never a correctness issue.
        """
        return None

    def upsert_page_hashes(self, job_id: str, hashes: dict) -> None:
        """Record ``{page_number: content_hash}`` for a paginated document.

        Written once per (re-)index by the storage stage, from the same
        buffered chunk text StorageWorker already has -- so this costs no
        extra extraction pass. Read back by ExtractionWorker on the NEXT
        re-index (via ``get_page_hashes``) to decide which pages actually
        need reprocessing -- see stage_workers.ExtractionWorker.run_once and
        docs/CHANGELOG.md. Chunk numbering doesn't need to stay stable per
        page for this to work: a reprocessed page's new chunks are numbered
        upward from whatever the job's current highest chunk_index is
        (``ChunkStore.get_max_chunk_index``), so they can never collide with
        an untouched page's existing numbers regardless of how many chunks
        either page produces.

        Concrete no-op default, like ``update_path``.
        """
        return None

    def get_page_hashes(self, job_id: str) -> dict:
        """Return ``{page_number: content_hash}`` previously recorded by
        ``upsert_page_hashes``, or ``{}`` if none stored.

        Concrete no-op default returns ``{}`` -- an implementation/fake that
        doesn't override this makes every page look "changed" (no stored
        hash to match), which only costs full reprocessing, the same as
        every page always did before this method existed. Never silently
        wrong, only ever less optimal.
        """
        return {}

    def delete_page_hashes(self, job_id: str, page_numbers) -> None:
        """Remove stored hashes for page numbers that no longer exist in the
        document (a page was deleted from a paginated file). Without this,
        a stale hash lingers in the ``pages`` table forever -- harmless (it's
        never matched against a page number that doesn't exist), but left
        for hygiene rather than silently accepted as permanent debris.

        Concrete no-op default, like ``update_path``.
        """
        return None

    def upsert_identity(
        self, job_id: str, path: str, path_normalized: str, content_hash: str
    ) -> None:
        """Create or update the identity/change-detection columns for a job.

        This is discovery's write, not the storage stage's: it has to land
        immediately when a file is first seen (or its content changes), not
        minutes later when extraction/embedding finish -- the very next scan
        needs ``content_hash`` to already be there to compare against.
        Deliberately separate from ``upsert_basic`` (name/size/etc, written by
        the storage stage from extracted metadata) so the two can never race
        or clobber each other's columns.

        Concrete no-op default, like ``update_path``/``update_stat``: a fake
        that never implements this just never populates identity columns,
        which only disables rename/change-detection for that fake, not
        correctness of what it does implement.
        """
        return None

    def update_path(self, job_id: str, new_path: str) -> None:
        """Update a file's stored path after it is moved on disk.

        Concrete no-op by default so lightweight implementations (test fakes)
        need not persist it. The permanent adapter overrides this to keep
        search "Open file" and citations pointing at the moved file, AND
        refreshes ``name``/``extension``/``path_normalized`` to match --
        all three are derived from path and must move with it, or a real
        implementation would silently keep showing the pre-rename filename
        and (worse) never again match the file at its new path on the
        cheap discovery fast-path. Additive: no existing behavior or
        implementation changes.
        """
        return None
