"""Replacing an indexed version without a window where neither version exists.

Extraction used to delete a changed page's permanent chunks and vectors the
moment it re-read the page. The replacement is not written until StorageWorker
runs -- several stages later, after embedding and after the image fan-in
barrier -- so any failure in between left the document with neither its old
version nor its new one, and a previously searchable document silently stopped
being searchable.

Deletion now happens inside the commit, in
``StorageWorker._replace_previous_version``. These tests pin both halves: the
old version really is gone once the new one lands, and it really does survive
when the new one never arrives.

Fakes stand in for the stores so the failure can be injected precisely; the
end-to-end behaviour against real PostgreSQL is verified separately (see
docs/security/VECTOR_EMBEDDING_WEAKNESSES.md).
"""
from __future__ import annotations

import pytest

from omnifile.modules.text_indexing.application.stage_workers import StorageWorker


class FakeChunkStore:
    """Permanent chunk store: job_id -> {page_number: [vector_id, ...]}."""

    def __init__(self) -> None:
        self.pages: dict[str, dict[object, list[int]]] = {}

    def seed(self, job_id: str, page_number, vector_ids: list[int]) -> None:
        self.pages.setdefault(job_id, {})[page_number] = list(vector_ids)

    def get_vector_ids_by_job(self, job_id):
        return [v for ids in self.pages.get(job_id, {}).values() for v in ids]

    def get_vector_ids_by_job_and_page(self, job_id, page_number):
        return list(self.pages.get(job_id, {}).get(page_number, []))

    def delete_by_job_id(self, job_id):
        self.pages.pop(job_id, None)

    def delete_by_job_id_and_page(self, job_id, page_number):
        self.pages.get(job_id, {}).pop(page_number, None)

    def save_many(self, records):
        for r in records:
            self.pages.setdefault(r.job_id, {}).setdefault(r.page_number, []).append(
                r.vector_id
            )


class FakeVectorStore:
    def __init__(self) -> None:
        self.removed: list[int] = []

    def remove(self, ids):
        self.removed.extend(int(i) for i in ids)


def _worker(chunk_store, vector_store):
    """A StorageWorker with only the collaborators these tests exercise."""
    return StorageWorker(
        jobs=None,
        metadata_buffer=None,
        chunks_buffer=None,
        vector_buffer=None,
        metadata_db=None,
        chunk_store=chunk_store,
        vector_store=vector_store,
        config=None,
    )


def _rows(page_numbers):
    return [{"page_number": p} for p in page_numbers]


def test_replacing_a_page_removes_exactly_that_page():
    chunks, vectors = FakeChunkStore(), FakeVectorStore()
    chunks.seed("job-1", 1, [101])
    chunks.seed("job-1", 2, [202])

    _worker(chunks, vectors)._replace_previous_version("job-1", _rows([2]))

    # Page 2's old data is gone; page 1 -- unchanged and never re-extracted --
    # must survive, or the page-skip optimization would silently destroy it.
    assert chunks.get_vector_ids_by_job_and_page("job-1", 1) == [101]
    assert chunks.get_vector_ids_by_job_and_page("job-1", 2) == []
    assert vectors.removed == [202]


def test_page_less_formats_replace_the_whole_job():
    """TXT/DOCX/MD/CSV carry no page number and are rewritten wholesale."""
    chunks, vectors = FakeChunkStore(), FakeVectorStore()
    chunks.seed("job-1", None, [1, 2, 3])

    _worker(chunks, vectors)._replace_previous_version("job-1", _rows([None]))

    assert chunks.get_vector_ids_by_job("job-1") == []
    assert sorted(vectors.removed) == [1, 2, 3]


def test_image_derived_chunks_are_replaced_with_their_page():
    """Image chunks share the parent job_id and carry the page they came from,
    so replacing a page must take its VLM-derived text with it -- otherwise a
    caption describing removed content stays searchable."""
    chunks, vectors = FakeChunkStore(), FakeVectorStore()
    chunks.seed("job-1", 3, [301, 302])  # 301 = text, 302 = image-derived

    _worker(chunks, vectors)._replace_previous_version("job-1", _rows([3]))

    assert chunks.get_vector_ids_by_job_and_page("job-1", 3) == []
    assert sorted(vectors.removed) == [301, 302]


def test_first_time_index_deletes_nothing():
    chunks, vectors = FakeChunkStore(), FakeVectorStore()
    _worker(chunks, vectors)._replace_previous_version("new-job", _rows([1, 2]))
    assert vectors.removed == []


def test_nothing_is_deleted_before_the_replacement_is_in_hand():
    """The regression this whole change exists for.

    ``_replace_previous_version`` is reached only from ``_persist_chunks``,
    after the new rows have been read out of the buffer -- so a job that never
    reaches storage cannot have deleted anything. Asserted on the call order in
    source, because the guarantee is *where* the deletion happens.
    """
    import inspect

    source = inspect.getsource(StorageWorker._persist_chunks)
    rows_read = source.index("self._chunks_buffer.get_by_job_id(job_id)")
    empty_guard = source.index("if not rows:")
    replace_at = source.index("self._replace_previous_version(")
    save_at = source.index("self._chunk_store.save_many(")

    assert rows_read < empty_guard < replace_at < save_at

    # And extraction must no longer destroy anything for a changed page.
    from omnifile.modules.text_indexing.application.stage_workers import ExtractionWorker

    extraction = inspect.getsource(ExtractionWorker.run_once)
    assert "_clear_whole_job" not in extraction
    # The only clearing left in extraction is for pages that vanished from the
    # document -- that content is gone from the source either way.
    assert extraction.count("self._clear_page(") == 1
    assert "stale_pages" in extraction


def test_an_empty_buffer_replaces_nothing():
    """A job whose extraction produced no chunks must not wipe the last good
    version on its way to failing."""
    chunks, vectors = FakeChunkStore(), FakeVectorStore()
    chunks.seed("job-1", 1, [101])

    worker = _worker(chunks, vectors)

    class EmptyBuffer:
        def get_by_job_id(self, job_id):
            return []

    worker._chunks_buffer = EmptyBuffer()
    worker._persist_chunks("job-1")

    assert chunks.get_vector_ids_by_job_and_page("job-1", 1) == [101]
    assert vectors.removed == []


@pytest.mark.parametrize("pages", [[1, 1, 2], [2, 1]])
def test_repeated_pages_are_replaced_once(pages):
    chunks, vectors = FakeChunkStore(), FakeVectorStore()
    chunks.seed("job-1", 1, [101])
    chunks.seed("job-1", 2, [202])

    _worker(chunks, vectors)._replace_previous_version("job-1", _rows(pages))

    assert sorted(vectors.removed) == [101, 202]
