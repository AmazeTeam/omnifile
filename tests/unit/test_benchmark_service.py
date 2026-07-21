"""Benchmark service helpers that need no network or database.

The heavy paths (index_dataset / score_dataset) are exercised by the CLI against
real BEIR + PostgreSQL; here we cover the pure manifest/registry logic.
"""
from __future__ import annotations

import json

import pytest

from omnifile.modules.benchmark import service


def test_dataset_db_name_is_a_valid_isolated_identifier():
    assert service.dataset_db_name("scifact") == "omnifile_beir_scifact"
    # dashes and case are normalised to a safe identifier
    assert service.dataset_db_name("Trec-COVID") == "omnifile_beir_trec_covid"


def test_swap_db_replaces_only_the_database_name():
    url = "postgresql://user:pw@localhost:5432/omnifile_test"
    assert service._swap_db(url, "omnifile_beir_scifact") == (
        "postgresql://user:pw@localhost:5432/omnifile_beir_scifact"
    )


def test_is_indexed_and_read_manifest(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "ARTIFACT_ROOT", tmp_path)
    assert service.is_indexed("scifact") is False
    assert service.read_manifest("scifact") is None

    ddir = service.dataset_dir("scifact")
    ddir.mkdir(parents=True)
    payload = {"dataset": "scifact", "n_docs": 5183, "indexed_at": "2026-01-01T00:00:00Z",
               "embedding_model": "m", "db_name": "omnifile_beir_scifact"}
    service.manifest_path("scifact").write_text(json.dumps(payload), encoding="utf-8")

    assert service.is_indexed("scifact") is True
    assert service.read_manifest("scifact")["n_docs"] == 5183


def test_list_datasets_reflects_indexed_state(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "ARTIFACT_ROOT", tmp_path)
    ddir = service.dataset_dir("nfcorpus")
    ddir.mkdir(parents=True)
    service.manifest_path("nfcorpus").write_text(
        json.dumps({"n_docs": 3633, "indexed_at": "t", "embedding_model": "m"}),
        encoding="utf-8",
    )

    rows = {r["name"]: r for r in service.list_datasets()}
    assert rows["nfcorpus"]["indexed"] is True
    assert rows["nfcorpus"]["n_docs"] == 3633
    assert rows["scifact"]["indexed"] is False
    assert rows["scifact"]["n_docs"] is None
    # every known dataset carries its static registry info regardless of indexing
    assert rows["scifact"]["docs"] == service.DATASETS["scifact"].docs


def test_estimated_minutes_scales_down_with_workers():
    single = service.estimated_minutes("scifact", embed_workers=1)
    many = service.estimated_minutes("scifact", embed_workers=8)
    assert single > many > 0


def test_select_docs_keeps_relevant_and_pads_with_distractors():
    corpus = {str(i): ("", f"doc {i}") for i in range(100)}
    queries = {"q1": "text"}
    qrels = {"q1": {"5": 1, "6": 2}}  # docs 5 and 6 are relevant

    selected = service.select_docs(corpus, queries, qrels, n_docs=10)
    assert {"5", "6"} <= selected  # relevant docs always kept
    assert len(selected) == 10

    # 0 = full corpus
    assert service.select_docs(corpus, queries, qrels, n_docs=0) == set(corpus)


def test_materialise_names_files_after_doc_ids(tmp_path):
    corpus = {"MED-1": ("Title", "body text"), "MED-2": ("", "no title body")}
    mapping = service.materialise(corpus, {"MED-1", "MED-2"}, tmp_path)
    assert mapping == {"MED-1.txt": "MED-1", "MED-2.txt": "MED-2"}
    assert (tmp_path / "MED-1.txt").read_text(encoding="utf-8").startswith("Title")


def test_evaluate_ranks_perfectly_when_search_returns_the_relevant_doc():
    class FakeResult:
        def __init__(self, job_id):
            self.job_id = job_id

    class FakeService:
        def search(self, query):
            return [FakeResult("job-rel"), FakeResult("job-other")]

    job_to_doc = {"job-rel": "D1", "job-other": "D2"}
    report = service.evaluate(
        FakeService(), job_to_doc, {"q1": "question"}, {"q1": {"D1": 1}},
        ["q1"], service.SearchStrategy.HYBRID, top_k=10, scorable={"D1", "D2"},
    )
    assert report["ndcg"] == pytest.approx(1.0)
    assert report["recall"] == pytest.approx(1.0)
    assert report["mrr"] == pytest.approx(1.0)
