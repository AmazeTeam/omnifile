"""Per-folder document counts for Library.

The bug: every folder card showed the same cumulative running total (6, 9, 21
for folders holding 6, 3 and 12 documents). The cause was the frontend reading
`GET /index/status`'s `counts.done` -- a single global tally of the *transient
jobs buffer* -- and assigning it to whichever folder had just finished.

Two things were wrong with that source, and both matter:
  - it is global, so it can never answer a per-folder question; and
  - it is the transient buffer, which housekeeping prunes, so a fully indexed
    folder eventually reports zero (see CLAUDE.md).

The fix counts against the permanent `metadata` table, scoped by path prefix.
"""
from __future__ import annotations

from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB


class FakeMetadataDB(MetadataDB):
    """Exercises the port's default implementation, not a reimplementation."""

    def __init__(self, paths: dict) -> None:
        self._paths = paths

    def upsert_basic(self, job_id, metadata) -> None: ...
    def upsert_inferred(self, job_id, metadata) -> None: ...

    def exists(self, job_id: str) -> bool:
        return job_id in self._paths

    def delete_by_job_id(self, job_id: str) -> bool:
        return self._paths.pop(job_id, None) is not None

    def get_by_job_id(self, job_id: str):
        return None

    def list_job_ids_by_path_prefix(self, prefix: str) -> list:
        return [j for j, p in self._paths.items() if p.startswith(prefix)]


A = "/docs/folder a/"
B = "/docs/folder b/"
C = "/docs/folder c/"


def _corpus() -> dict:
    paths = {}
    for i in range(6):
        paths[f"a{i}"] = f"{A}f{i}.pdf"
    for i in range(3):
        paths[f"b{i}"] = f"{B}f{i}.pdf"
    for i in range(12):
        paths[f"c{i}"] = f"{C}f{i}.pdf"
    return paths


def test_each_folder_reports_only_its_own_documents():
    """The headline case: 6/3/12, never the cumulative 6/9/21."""
    counts = FakeMetadataDB(_corpus()).count_by_path_prefixes([A, B, C])
    assert counts == {A: 6, B: 3, C: 12}


def test_counts_are_independent_of_which_folders_are_asked_about():
    """A count must not depend on what else happens to be in the index."""
    db = FakeMetadataDB(_corpus())
    assert db.count_by_path_prefixes([B]) == {B: 3}
    assert db.count_by_path_prefixes([B, A, C])[B] == 3


def test_removing_one_folder_leaves_the_others_untouched():
    paths = _corpus()
    db = FakeMetadataDB(paths)
    for job_id in db.list_job_ids_by_path_prefix(C):
        db.delete_by_job_id(job_id)

    assert db.count_by_path_prefixes([A, B, C]) == {A: 6, B: 3, C: 0}


def test_a_folder_with_nothing_indexed_reports_zero_not_a_missing_key():
    """The card renders "0 documents"; a missing key would render nothing."""
    counts = FakeMetadataDB(_corpus()).count_by_path_prefixes(["/docs/empty/"])
    assert counts == {"/docs/empty/": 0}


def test_a_sibling_folder_sharing_a_name_prefix_is_not_counted():
    """"folder a" must not absorb "folder a-2024" -- what the trailing
    separator on the prefix is for."""
    paths = _corpus()
    paths["leak"] = "/docs/folder a-2024/report.pdf"

    assert FakeMetadataDB(paths).count_by_path_prefixes([A])[A] == 6


def test_removing_a_single_file_decrements_only_its_folder():
    paths = _corpus()
    db = FakeMetadataDB(paths)
    db.delete_by_job_id("a0")

    assert db.count_by_path_prefixes([A, B, C]) == {A: 5, B: 3, C: 12}


def test_a_failed_file_never_counted_because_it_never_reached_metadata():
    """Failure semantics come for free from counting the permanent index.

    A file that failed extraction has no `metadata` row, so it cannot inflate
    the count -- no separate status filtering is needed, and none is done.
    """
    paths = _corpus()  # a 7th file in folder A failed -> simply absent here
    assert FakeMetadataDB(paths).count_by_path_prefixes([A])[A] == 6


def test_no_prefixes_asks_nothing():
    assert FakeMetadataDB(_corpus()).count_by_path_prefixes([]) == {}


def test_the_same_prefix_asked_for_twice_is_not_double_counted():
    """Found in live verification, not by a unit test -- worth pinning.

    Two folder paths can normalize to one prefix (on Windows "C:\\Docs" and
    "c:\\docs" are the same folder). The Postgres implementation unnests the
    prefixes into a table and joins, so duplicates matched every file once per
    duplicate and GROUP BY collapsed them into a single doubled count: a
    6-document folder reported 12 over real HTTP. Fixed with SELECT DISTINCT.
    """
    counts = FakeMetadataDB(_corpus()).count_by_path_prefixes([A, A, A])
    assert counts == {A: 6}
