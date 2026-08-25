"""Route-level tests for POST /ask/scope/resolve -- no real backend,
metadata_db is a fake wired in via dependency_overrides, real temp files on
disk so the isFolder filesystem check has something real to check against."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from omnifile.apps.api.dependencies import get_metadata_db
from omnifile.apps.api.routes.ask import router
from omnifile.modules.discoverer.domain.hashing import normalize_path


class FakeMetadataDB:
    """path_normalized -> job_id, scripted per test. Mirrors get_by_path's
    real contract (exact match) and list_job_ids_by_path_prefix's (raw,
    unnormalized -- but resolved, see ask.py's own comment on why -- prefix
    match)."""

    def __init__(
        self, job_id_by_normalized_path: dict[str, str], job_id_by_path: dict[str, str] | None = None
    ) -> None:
        self._by_path = job_id_by_normalized_path
        # Raw (case-preserved) `path` column, for prefix matching -- separate
        # from `_by_path` (`path_normalized`) the same way the real table has
        # both columns.
        self._raw_by_path = job_id_by_path or {}

    def get_by_path(self, path_normalized: str):
        job_id = self._by_path.get(path_normalized)
        if job_id is None:
            return None

        class _Record:
            pass

        record = _Record()
        record.job_id = job_id
        return record

    def list_job_ids_by_path_prefix(self, prefix: str) -> list[str]:
        return [job_id for path, job_id in self._raw_by_path.items() if path.startswith(prefix)]


def _client(metadata_db: FakeMetadataDB) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_metadata_db] = lambda: metadata_db
    return TestClient(app)


def test_an_indexed_file_resolves_as_a_file_with_its_job_id(tmp_path):
    indexed_file = tmp_path / "report.pdf"
    indexed_file.write_text("content")
    metadata_db = FakeMetadataDB({normalize_path(indexed_file): "job-1"})

    resp = _client(metadata_db).post("/ask/scope/resolve", json={"paths": [str(indexed_file)]})

    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["isFolder"] is False
    assert item["jobIds"] == ["job-1"]
    assert item["docCount"] == 1


def test_an_unindexed_file_still_resolves_as_a_file_not_a_folder(tmp_path):
    """Regression guard, found live: the "not found in the database" branch
    used to default straight to isFolder=True with no filesystem check at
    all, so a real, unindexed FILE was misreported as a folder -- which
    matters because the desktop app offers different "Index this file" vs
    "Index this folder" actions, and different POST /index semantics (one
    file vs. a recursive walk), off this exact field."""
    unindexed_file = tmp_path / "not-indexed-yet.txt"
    unindexed_file.write_text("content")
    metadata_db = FakeMetadataDB({})  # nothing indexed

    resp = _client(metadata_db).post("/ask/scope/resolve", json={"paths": [str(unindexed_file)]})

    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["isFolder"] is False
    assert item["jobIds"] == []
    assert item["docCount"] == 0


def test_an_unindexed_folder_resolves_as_a_folder(tmp_path):
    empty_folder = tmp_path / "some-folder"
    empty_folder.mkdir()
    metadata_db = FakeMetadataDB({})

    resp = _client(metadata_db).post("/ask/scope/resolve", json={"paths": [str(empty_folder)]})

    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["isFolder"] is True
    assert item["jobIds"] == []
    assert item["docCount"] == 0


def test_a_path_that_no_longer_exists_on_disk_falls_back_to_the_folder_branch(tmp_path):
    """No third "missing" state exists in the wire response -- a path that
    was deleted/unmounted since being picked still resolves to something
    (an empty folder-prefix match), rather than raising."""
    missing_path = tmp_path / "deleted-file.txt"  # never created
    metadata_db = FakeMetadataDB({})

    resp = _client(metadata_db).post("/ask/scope/resolve", json={"paths": [str(missing_path)]})

    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["isFolder"] is True
    assert item["jobIds"] == []


def test_mixed_file_and_folder_paths_in_one_request(tmp_path):
    indexed_file = tmp_path / "report.pdf"
    indexed_file.write_text("content")
    unindexed_file = tmp_path / "draft.txt"
    unindexed_file.write_text("content")
    folder = tmp_path / "docs"
    folder.mkdir()

    metadata_db = FakeMetadataDB({normalize_path(indexed_file): "job-1"})
    resp = _client(metadata_db).post(
        "/ask/scope/resolve",
        json={"paths": [str(indexed_file), str(unindexed_file), str(folder)]},
    )

    assert resp.status_code == 200
    items = {item["path"]: item for item in resp.json()["items"]}
    assert items[str(indexed_file)]["isFolder"] is False
    assert items[str(indexed_file)]["jobIds"] == ["job-1"]
    assert items[str(unindexed_file)]["isFolder"] is False
    assert items[str(unindexed_file)]["jobIds"] == []
    assert items[str(folder)]["isFolder"] is True
    assert resp.json()["jobIds"] == ["job-1"]


def test_an_unresolved_file_path_still_matches_its_resolved_stored_identity(tmp_path):
    """Real bug, found live via the Ask 'Index file' flow: File_Discoverer
    resolves every path (Path(path).resolve()) before storing it -- true
    on-disk case, `.`/`..` collapsed, symlinks/junctions followed -- so a
    client-supplied path that `.resolve()` would change could index
    successfully and STILL never resolve as indexed here, forever (not a
    timing race -- the two sides were comparing different strings for the
    same file, so polling again changed nothing). Reproduced here with a
    `..` traversal, something plain lowercasing could never fix, to prove
    this is genuinely about resolution, not case."""
    sub = tmp_path / "sub"
    sub.mkdir()
    indexed_file = tmp_path / "report.pdf"
    indexed_file.write_text("content")
    unresolved_path = sub / ".." / "report.pdf"  # resolves to indexed_file
    assert not str(unresolved_path) == str(indexed_file)  # genuinely different strings

    metadata_db = FakeMetadataDB({normalize_path(indexed_file): "job-1"})
    resp = _client(metadata_db).post("/ask/scope/resolve", json={"paths": [str(unresolved_path)]})

    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["isFolder"] is False
    assert item["jobIds"] == ["job-1"]
    assert item["docCount"] == 1
    # The response is still keyed by what the caller sent, not the resolved
    # form -- the frontend looks its own attachment up by the exact string
    # it holds (attachments-store.ts's `byPath` map).
    assert item["path"] == str(unresolved_path)


def test_an_unresolved_folder_path_still_matches_files_indexed_under_its_resolved_form(tmp_path):
    """Same bug, folder case: the prefix match must compare against the
    resolved folder path too, or every file discovery indexed underneath it
    (stored under the resolved prefix) silently fails to match."""
    sub = tmp_path / "sub"
    sub.mkdir()
    docs = tmp_path / "docs"
    docs.mkdir()
    indexed_file = docs / "report.pdf"
    unresolved_docs = sub / ".." / "docs"
    assert not str(unresolved_docs) == str(docs)

    metadata_db = FakeMetadataDB({}, job_id_by_path={str(indexed_file): "job-1"})
    resp = _client(metadata_db).post("/ask/scope/resolve", json={"paths": [str(unresolved_docs)]})

    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["isFolder"] is True
    assert item["jobIds"] == ["job-1"]
    assert item["docCount"] == 1
