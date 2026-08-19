"""End-to-end: the whole LangGraph agent on a real temp folder.

Fake LLM (fixed scheme), real LocalFileOps, MemorySaver checkpointer. No network,
no DB, no user desktop. Proves: plan (no moves) -> approve -> execute (moves) ->
undo (restores), plus reject and the approval gate.
"""
from __future__ import annotations

import json

import pytest

from omnifile.config.agent import AgentConfig
from omnifile.config.organization_taxonomy import emergent_taxonomy
from omnifile.config.worker import WorkerConfig
from omnifile.modules.agentic.application.factory import build_organization_agent
from omnifile.modules.agentic.domain.entities import ApprovalDecision
from omnifile.modules.shared.schemas import Answer


class SchemeLLM:
    """Fake LLMClient: proposes Reports/ for text and Photos/ for images.

    Deliberately not "Documents"/"Images": both are on the generic-name reject
    list (config/organization_taxonomy.GENERIC_NAMES), so a scheme using them
    is routed to the review lane and correctly moves nothing. This test is
    about the plan/approve/execute/undo lifecycle, not about that rule -- which
    has its own tests.
    """

    def generate(self, messages):
        payload = json.loads(messages[-1].content[0].text)
        docs, imgs = [], []
        for f in payload["files"]:
            # id-based contract: the listing carries no paths at all.
            (imgs if f["kind"] == "image" else docs).append(f["id"])
        folders = []
        if docs:
            folders.append({"name": "Reports", "rationale": "text files", "files": docs})
        if imgs:
            folders.append({"name": "Photos", "rationale": "image files", "files": imgs})
        return Answer(text=json.dumps({"folders": folders}), citations=[])


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "report.pdf").write_text("annual report", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("meeting notes", encoding="utf-8")
    (tmp_path / "photo.png").write_bytes(b"\x89PNG fake")
    return tmp_path


@pytest.fixture
def agent(folder):
    return build_organization_agent(
        WorkerConfig(metadata_database_url=None),
        # Emergent naming: this test asserts the end-to-end plan/approve/execute
        # /undo cycle over the fake LLM's own folder names ("Reports",
        # "Photos"). Canonical naming is exercised separately in
        # test_organization_resilience.py; pinning it here too would make an
        # unrelated taxonomy change fail the lifecycle test.
        AgentConfig(taxonomy=emergent_taxonomy()),
        llm_client=SchemeLLM(),
        metadata_db=None,          # un-indexed: profile from filesystem only
        # file_ops defaults to the REAL LocalFileOps
        checkpointer=None,         # defaults to MemorySaver
    )


def test_plan_moves_nothing_and_proposes_folders(agent, folder):
    plan = agent.plan(folder)

    # Dry run: the files are all still where they were.
    assert (folder / "report.pdf").exists()
    assert (folder / "photo.png").exists()
    # It proposed a Reports + Photos split.
    names = {sf.name for sf in plan.scheme}
    assert names == {"Reports", "Photos"}
    assert len(plan.moves) == 3  # all three files move into subfolders


def test_approved_execution_moves_files(agent, folder):
    plan = agent.plan(folder)
    report = agent.execute(plan, ApprovalDecision(status="approved"))

    assert len(report.moved) == 3
    assert not report.failed
    assert (folder / "Reports" / "report.pdf").exists()
    assert (folder / "Reports" / "notes.txt").exists()
    assert (folder / "Photos" / "photo.png").exists()
    # Originals are gone (moved, not copied).
    assert not (folder / "report.pdf").exists()


def test_undo_restores_original_layout(agent, folder):
    plan = agent.plan(folder)
    report = agent.execute(plan, ApprovalDecision(status="approved"))

    undo = agent.undo(report)

    assert len(undo.moved) == 3
    assert (folder / "report.pdf").exists()
    assert (folder / "photo.png").exists()
    assert not (folder / "Reports").exists() or not any((folder / "Reports").iterdir())


def test_rejected_execution_moves_nothing(agent, folder):
    plan = agent.plan(folder)
    report = agent.execute(plan, ApprovalDecision(status="rejected"))

    assert not report.moved
    assert (folder / "report.pdf").exists()  # untouched
    assert not (folder / "Reports").exists()


def test_the_approval_gate_is_not_skippable(agent, folder):
    """plan() alone must never touch the disk — execution needs a separate call."""
    agent.plan(folder)
    # No execute() called: everything is exactly as it was.
    assert {p.name for p in folder.iterdir()} == {"report.pdf", "notes.txt", "photo.png"}


def test_empty_folder_yields_no_moves(agent, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    plan = agent.plan(empty)
    assert plan.moves == []
