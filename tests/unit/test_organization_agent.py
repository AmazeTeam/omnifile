"""Node-level tests: scan/profile/plan_moves/propose_scheme + routing.

Uses the in-memory IFileOps fake and a fake MetadataDB (real implementations of
the ports). No LLM, no disk beyond tmp_path.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from omnifile.config.agent import AgentConfig
from omnifile.config.organization_taxonomy import emergent_taxonomy
from omnifile.modules.agentic.application import nodes
from omnifile.modules.agentic.application.deps import AgentDeps
from omnifile.modules.agentic.application.organization_graph import _route_on_decision
from omnifile.modules.agentic.domain.entities import FileProfile, SchemeFolder
from omnifile.modules.agentic.infrastructure.in_memory_file_ops import InMemoryFileOps
from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB
from omnifile.modules.shared.schemas import (
    Answer,
    BasicMetadata,
    InferredMetadata,
    MetadataRecord,
)


class FakeMetadataDB(MetadataDB):
    """In-memory MetadataDB: one indexed record, keyed by path prefix."""

    def __init__(self, records: dict[str, MetadataRecord]) -> None:
        self._by_job = records

    def upsert_basic(self, job_id, metadata): ...
    def upsert_inferred(self, job_id, metadata): ...
    def exists(self, job_id): return job_id in self._by_job
    def delete_by_job_id(self, job_id): return self._by_job.pop(job_id, None) is not None
    def get_by_job_id(self, job_id): return self._by_job.get(job_id)

    def list_job_ids_by_path_prefix(self, prefix):
        return [j for j, r in self._by_job.items()
                if str(r.basic.path).startswith(str(prefix))]


def _record(job_id, path, *, summary, language) -> MetadataRecord:
    now = datetime.now(timezone.utc)
    return MetadataRecord(
        job_id=job_id,
        basic=BasicMetadata(path=Path(path), name=Path(path).name,
                            extension=Path(path).suffix.lstrip("."), size_bytes=123,
                            created_at=now, last_modified=now),
        inferred=InferredMetadata(title="Doc", author=None, page_count=1,
                                  language=language, summary=summary),
        created_at=now, updated_at=now,
    )


def _deps(file_ops=None, metadata_db=None, llm_client=None, config=None) -> AgentDeps:
    return AgentDeps(config=config or AgentConfig(), file_ops=file_ops or InMemoryFileOps(),
                    metadata_db=metadata_db, llm_client=llm_client)


def _emergent() -> AgentConfig:
    """Canonical taxonomy off, for tests about the id contract rather than names."""
    return AgentConfig(taxonomy=emergent_taxonomy())


# ── scan_folder ─────────────────────────────────────────────────────────────


def test_scan_lists_files_not_dirs(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    out = nodes.scan_folder(_deps())({"folder_path": str(tmp_path)})
    assert out["discovered_files"] == [str(tmp_path / "a.txt")]


def test_scan_missing_folder_reports_error(tmp_path):
    out = nodes.scan_folder(_deps())({"folder_path": str(tmp_path / "nope")})
    assert out["discovered_files"] == []
    assert out["errors"]


# ── profile_files ───────────────────────────────────────────────────────────


def test_profile_uses_indexed_metadata(tmp_path):
    f = tmp_path / "report.pdf"
    f.write_text("x", encoding="utf-8")
    db = FakeMetadataDB({"j1": _record("j1", f, summary="A financial report.", language="en")})
    out = nodes.profile_files(_deps(metadata_db=db))(
        {"folder_path": str(tmp_path), "discovered_files": [str(f)]}
    )
    prof = out["file_profiles"][0]
    assert prof.indexed is True
    assert prof.summary == "A financial report."
    assert prof.language == "en"
    assert prof.job_id == "j1"


def test_profile_falls_back_for_unindexed(tmp_path):
    f = tmp_path / "mystery.png"
    f.write_bytes(b"img")
    out = nodes.profile_files(_deps(metadata_db=FakeMetadataDB({})))(
        {"folder_path": str(tmp_path), "discovered_files": [str(f)]}
    )
    prof = out["file_profiles"][0]
    assert prof.indexed is False
    assert prof.source_kind == "image"       # by extension
    assert out["warnings"]                    # flagged as un-indexed


# ── propose_scheme ──────────────────────────────────────────────────────────


def _profiles():
    return [
        FileProfile(path=Path("/f/a.pdf"), name="a.pdf", extension=".pdf", size_bytes=1,
                    indexed=False, source_kind="text"),
        FileProfile(path=Path("/f/b.png"), name="b.png", extension=".png", size_bytes=1,
                    indexed=False, source_kind="image"),
    ]


def test_propose_falls_back_to_group_by_kind_without_llm():
    out = nodes.propose_scheme(_deps(llm_client=None))({"file_profiles": _profiles()})
    names = {sf.name for sf in out["scheme"]}
    assert "Images" in names           # the .png grouped as an image


def test_propose_parses_llm_json():
    """The scheme contract is id-based: the listing carries opaque ids, and the
    model answers with those ids -- never a path (see _listing_entry)."""
    class LLM:
        def generate(self, messages):
            listing = json.loads(messages[-1].content[0].text)["files"]
            assert all("path" not in f for f in listing), "path leaked into the prompt"
            ids = [f["id"] for f in listing]
            return Answer(text=json.dumps({"folders": [
                {"name": "All", "rationale": "everything", "files": ids}]}), citations=[])

    out = nodes.propose_scheme(_deps(llm_client=LLM(), config=_emergent()))(
        {"file_profiles": _profiles()}
    )
    assert [sf.name for sf in out["scheme"]] == ["All"]
    assert len(out["scheme"][0].file_paths) == 2


def test_propose_ignores_model_invented_file_ids():
    """Ids the listing never contained are dropped, not resolved to something.

    An out-of-range or non-numeric id is the id-based equivalent of a fabricated
    path: the model naming a file it was not shown.
    """
    class LLM:
        def generate(self, messages):
            return Answer(text=json.dumps({"folders": [
                {"name": "All", "rationale": "x", "files": [0, 99, "../etc/passwd", None]}
            ]}), citations=[])

    out = nodes.propose_scheme(_deps(llm_client=LLM()))({"file_profiles": _profiles()})
    # Only the one real id (0) survives.
    assert len(out["scheme"][0].file_paths) == 1


def test_propose_bad_llm_output_degrades_to_fallback():
    class BadLLM:
        def generate(self, messages):
            return Answer(text="not json at all", citations=[])

    out = nodes.propose_scheme(_deps(llm_client=BadLLM()))({"file_profiles": _profiles()})
    assert out["scheme"]  # fell back, did not crash


# ── plan_moves ──────────────────────────────────────────────────────────────


def test_plan_moves_builds_scoped_moves(tmp_path):
    src = tmp_path / "a.pdf"
    scheme = [SchemeFolder(name="Docs", rationale="docs", file_paths=[src])]
    # discovered_files is the allow-list plan_moves validates sources against.
    # scan_folder always populates it in the real graph; supplying it here keeps
    # the unit under test in the state it actually runs in.
    out = nodes.plan_moves(_deps())(
        {"folder_path": str(tmp_path), "scheme": scheme,
         "discovered_files": [str(src)]}
    )
    move = out["moves"][0]
    assert move.dst == tmp_path / "Docs" / "a.pdf"


def test_plan_moves_resolves_collision(tmp_path):
    a = tmp_path / "x" / "a.pdf"      # two different sources, same target name
    b = tmp_path / "y" / "a.pdf"
    fops = InMemoryFileOps()
    scheme = [SchemeFolder(name="Docs", rationale="", file_paths=[a, b])]
    out = nodes.plan_moves(_deps(file_ops=fops))(
        {"folder_path": str(tmp_path), "scheme": scheme,
         "discovered_files": [str(a), str(b)]}
    )
    dsts = {str(m.dst) for m in out["moves"]}
    assert len(dsts) == 2            # the second was renamed, not collided


def test_plan_moves_warns_when_folder_is_read_only(tmp_path):
    src = tmp_path / "a.pdf"
    scheme = [SchemeFolder(name="Docs", rationale="", file_paths=[src])]
    fops = InMemoryFileOps(writable=False)     # simulate a read-only target
    out = nodes.plan_moves(_deps(file_ops=fops))(
        {"folder_path": str(tmp_path), "scheme": scheme,
         "discovered_files": [str(src)]}
    )
    assert out["moves"]                        # moves are still planned...
    assert any("read-only" in w for w in out["warnings"])  # ...but flagged first


def test_plan_moves_no_readonly_warning_when_writable(tmp_path):
    src = tmp_path / "a.pdf"
    scheme = [SchemeFolder(name="Docs", rationale="", file_paths=[src])]
    out = nodes.plan_moves(_deps(file_ops=InMemoryFileOps(writable=True)))(
        {"folder_path": str(tmp_path), "scheme": scheme}
    )
    assert not any("read-only" in w for w in out["warnings"])


def test_plan_moves_skips_files_already_in_place(tmp_path):
    # A file whose scheme target equals its current location -> no move.
    src = tmp_path / "Docs" / "a.pdf"
    scheme = [SchemeFolder(name="Docs", rationale="", file_paths=[src])]
    out = nodes.plan_moves(_deps())({"folder_path": str(tmp_path), "scheme": scheme})
    assert out["moves"] == []


# ── routing ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status,expected", [
    ("approved", "approved"), ("edit", "edit"),
    ("rejected", "rejected"), ("anything-else", "rejected"),
])
def test_route_on_decision(status, expected):
    assert _route_on_decision({"approval": {"status": status}}) == expected
