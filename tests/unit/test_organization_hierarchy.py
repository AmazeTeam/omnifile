"""Node-level tests for hierarchical organization.

Covers the four behaviours that are new and load-bearing: nested destinations,
the freeze rule that stops a recursive run flattening a structure the user
built, confidence gating, and batched classification (where an id no longer
equals an index into the whole run).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from omnifile.config.agent import AgentConfig
from omnifile.config.organization_taxonomy import emergent_taxonomy
from omnifile.modules.agentic.application import nodes
from omnifile.modules.agentic.application.deps import AgentDeps
from omnifile.modules.agentic.domain.entities import FileProfile, SchemeFolder
from omnifile.modules.agentic.infrastructure.in_memory_file_ops import InMemoryFileOps
from omnifile.modules.shared.schemas import Answer


def _deps(config=None, file_ops=None, llm_client=None) -> AgentDeps:
    return AgentDeps(
        config=config or AgentConfig(),
        file_ops=file_ops or InMemoryFileOps(),
        llm_client=llm_client,
    )


def _emergent(**kwargs) -> AgentConfig:
    """Config with the canonical taxonomy switched off.

    Used by tests about batching, id mapping and leaf folding -- mechanics that
    are independent of naming. With the canonical layer on, every made-up test
    label would legitimately resolve to the fallback and the assertion would be
    about taxonomy mapping rather than the mechanic under test. Canonical
    naming has its own tests in test_organization_resilience.py.
    """
    return AgentConfig(taxonomy=emergent_taxonomy(), **kwargs)


def _profile(path: Path, *, parent=None, summary=None, kind="text") -> FileProfile:
    return FileProfile(
        path=path, name=path.name, extension=path.suffix, size_bytes=1,
        indexed=summary is not None, summary=summary, source_kind=kind,
        parent_folder=parent,
    )


# ── nested destinations ─────────────────────────────────────────────────────


def test_plan_moves_creates_a_nested_destination(tmp_path):
    src = tmp_path / "yolo.pdf"
    scheme = [SchemeFolder("AI/Computer Vision", "cv", [src])]
    out = nodes.plan_moves(_deps())(
        {"folder_path": str(tmp_path), "scheme": scheme, "discovered_files": [str(src)]}
    )
    assert out["moves"][0].dst == tmp_path / "AI" / "Computer Vision" / "yolo.pdf"


def test_plan_moves_refuses_a_folder_name_that_escapes_the_root(tmp_path):
    """The scheme is untrusted even inside plan_moves -- it can arrive from an
    'edit' round-trip or a caller that never went through the parser."""
    src = tmp_path / "a.pdf"
    scheme = [SchemeFolder("../../Windows", "", [src])]
    out = nodes.plan_moves(_deps())(
        {"folder_path": str(tmp_path), "scheme": scheme, "discovered_files": [str(src)]}
    )
    assert out["moves"] == []
    assert any("unusable folder name" in w for w in out["warnings"])


def test_taxonomy_depth_is_capped_by_config(tmp_path):
    src = tmp_path / "a.pdf"
    scheme = [SchemeFolder("A/B/C/D/E", "", [src])]
    out = nodes.plan_moves(_deps(AgentConfig(max_depth=2)))(
        {"folder_path": str(tmp_path), "scheme": scheme, "discovered_files": [str(src)]}
    )
    assert out["moves"][0].dst == tmp_path / "A" / "B" / "a.pdf"


# ── the freeze rule: do not destroy existing structure ──────────────────────


def test_a_file_already_in_a_matching_folder_is_not_moved(tmp_path):
    """The core recursion safety property.

    Without this, a recursive run proposes a first-level folder for every file
    in every subtree -- which passes every containment check and flattens the
    user's structure completely.
    """
    src = tmp_path / "AI" / "Computer Vision" / "yolo.pdf"
    profiles = [_profile(src, parent="AI/Computer Vision")]
    scheme = [SchemeFolder("AI/Computer Vision", "cv", [src])]
    out = nodes.plan_moves(_deps())({
        "folder_path": str(tmp_path), "scheme": scheme,
        "file_profiles": profiles, "discovered_files": [str(src)],
    })
    assert out["moves"] == []
    # Reported as already-filed, not silently dropped: the count is what tells
    # the user those files were looked at and deliberately left alone.
    assert [m.status for m in out["review"]] == ["skipped"]


def test_a_file_in_a_deeper_matching_folder_is_reported_as_already_filed(tmp_path):
    """Distinct from the exact no-op above: here the destination really differs,
    so the freeze rule (not validate_move's same-file check) is what catches it."""
    src = tmp_path / "AI" / "Computer Vision" / "YOLO" / "yolo.pdf"
    profiles = [_profile(src, parent="AI/Computer Vision/YOLO")]
    scheme = [SchemeFolder("AI/Computer Vision", "cv", [src])]
    out = nodes.plan_moves(_deps())({
        "folder_path": str(tmp_path), "scheme": scheme,
        "file_profiles": profiles, "discovered_files": [str(src)],
    })
    assert out["moves"] == []
    assert [m.status for m in out["review"]] == ["skipped"]


def test_freeze_tolerates_spelling_differences(tmp_path):
    """A user's "Machine Learning" satisfies a proposed "machine learning".

    Otherwise the file is moved into a near-identical sibling folder, which is
    the worst of both outcomes: the structure is disturbed and nothing improves.
    """
    src = tmp_path / "Machine Learning" / "a.pdf"
    profiles = [_profile(src, parent="Machine Learning")]
    scheme = [SchemeFolder("machine learning", "", [src])]
    out = nodes.plan_moves(_deps())({
        "folder_path": str(tmp_path), "scheme": scheme,
        "file_profiles": profiles, "discovered_files": [str(src)],
    })
    assert out["moves"] == []


def test_a_deeper_existing_folder_satisfies_a_shallower_proposal(tmp_path):
    """Pulling a file UP a level destroys a distinction the user made."""
    src = tmp_path / "AI" / "Computer Vision" / "YOLO" / "a.pdf"
    profiles = [_profile(src, parent="AI/Computer Vision/YOLO")]
    scheme = [SchemeFolder("AI/Computer Vision", "", [src])]
    out = nodes.plan_moves(_deps())({
        "folder_path": str(tmp_path), "scheme": scheme,
        "file_profiles": profiles, "discovered_files": [str(src)],
    })
    assert out["moves"] == []


def test_a_genuinely_misfiled_file_is_still_moved(tmp_path):
    """The freeze rule must not become 'never move anything'."""
    src = tmp_path / "Downloads" / "yolo.pdf"
    profiles = [_profile(src, parent="Downloads")]
    scheme = [SchemeFolder("AI/Computer Vision", "cv", [src])]
    out = nodes.plan_moves(_deps())({
        "folder_path": str(tmp_path), "scheme": scheme,
        "file_profiles": profiles, "discovered_files": [str(src)],
    })
    assert out["moves"][0].dst == tmp_path / "AI" / "Computer Vision" / "yolo.pdf"


# ── confidence gating ───────────────────────────────────────────────────────


@pytest.mark.parametrize("confidence,moved", [
    ("high", True), ("medium", True), ("low", False), ("unknown", False),
])
def test_weak_classifications_are_reviewed_not_executed(tmp_path, confidence, moved):
    src = tmp_path / "mystery.pdf"
    scheme = [SchemeFolder("Finance", "guess", [src], confidence=confidence)]
    out = nodes.plan_moves(_deps())(
        {"folder_path": str(tmp_path), "scheme": scheme, "discovered_files": [str(src)]}
    )
    assert bool(out["moves"]) is moved
    if not moved:
        assert out["review"][0].status == "review"
        # The suggestion survives even though it is not executed.
        assert out["review"][0].category == "Finance"


def test_the_extension_fallback_never_moves_anything():
    """Grouping by extension answers a question nobody asked.

    It is offered as information, not executed as a decision -- which is why
    every fallback folder carries 'unknown'.
    """
    profiles = [_profile(Path("/f/a.pdf")), _profile(Path("/f/b.png"), kind="image")]
    out = nodes.propose_scheme(_deps(llm_client=None))({"file_profiles": profiles})
    assert all(sf.confidence == "unknown" for sf in out["scheme"])


def test_a_missing_confidence_field_means_high_not_unknown():
    """Absence of a signal is not evidence of a weak one.

    A model that ignores the confidence field would otherwise have every file
    held back, and organization that silently does nothing is a worse failure
    than organization acting on its best guess.
    """
    parsed = nodes._parse_scheme(
        json.dumps({"folders": [{"name": "Finance", "files": [0]}]}),
        {0: _profile(Path("/f/a.pdf"))},
    )
    assert parsed[0].confidence == "high"


# ── batching ────────────────────────────────────────────────────────────────


def test_batched_ids_map_to_the_right_files(tmp_path):
    """The single highest-risk bug in batching.

    Each batch's ids are a slice of the run, not range(len(profiles)). If the
    parser re-derived them by enumerating, every batch would map back onto the
    first N files and confidently move the wrong ones.
    """
    files = [tmp_path / f"f{i}.pdf" for i in range(5)]
    profiles = [_profile(p) for p in files]

    class EchoLLM:
        """Files each id into a folder named after that id."""

        def generate(self, messages):
            payload = json.loads(messages[-1].content[0].text)
            return Answer(text=json.dumps({"folders": [
                {"name": f"Bucket{f['id']}", "rationale": "", "confidence": "high",
                 "files": [f["id"]]}
                for f in payload["files"]
            ]}), citations=[])

    out = nodes.propose_scheme(_deps(_emergent(batch_size=2), llm_client=EchoLLM()))(
        {"file_profiles": profiles}
    )
    # Every file must land in the bucket named after its own index.
    placement = {
        str(path): sf.name for sf in out["scheme"] for path in sf.file_paths
    }
    for index, path in enumerate(files):
        assert placement[str(path)] == f"Bucket{index}", f"id {index} mapped to the wrong file"


def test_a_truncated_reply_is_recovered_by_splitting_not_dropped():
    """finish_reason='length' used to produce unparseable JSON indistinguishable
    from a bad answer, dropping the whole run to group-by-extension -- the
    'everything came back as PDF files' behaviour.

    It is now answered by splitting the batch, because a shorter reply is what
    actually fixes a reply that was too long. A batch that cannot be split any
    further still hands its files back, so nothing is lost either way.
    """

    class TruncatedLLM:
        """Truncates a multi-file batch; answers a single-file one."""

        def generate(self, messages):
            payload = json.loads(messages[-1].content[0].text)
            if len(payload["files"]) > 1:
                return Answer(text='{"folders": [{"name": "AI", "files": [0',
                              citations=[], finish_reason="length")
            return Answer(text=json.dumps({"folders": [
                {"name": "Engineering/Machine Learning", "rationale": "ml",
                 "confidence": "high", "files": [payload["files"][0]["id"]]},
            ]}), citations=[])

    profiles = [_profile(Path(f"/f/{name}.pdf")) for name in ("a", "b")]
    out = nodes.propose_scheme(_deps(llm_client=TruncatedLLM()))(
        {"file_profiles": profiles}
    )
    placed = {str(path) for folder in out["scheme"] for path in folder.file_paths}
    assert placed == {str(p.path) for p in profiles}, "no file may be lost to truncation"
    assert out["llm_metrics"]["truncatedReplies"] > 0
    assert out["llm_metrics"]["batchSplits"] > 0


def test_a_transient_failure_is_retried_and_no_file_is_lost():
    """Previously a single transient error dropped a whole batch and its files.
    The batch is now retried, so the run completes."""
    files = [Path(f"/f/f{i}.pdf") for i in range(4)]

    class FlakyLLM:
        calls = 0

        def generate(self, messages):
            FlakyLLM.calls += 1
            if FlakyLLM.calls == 1:
                raise RuntimeError("rate limited")
            payload = json.loads(messages[-1].content[0].text)
            return Answer(text=json.dumps({"folders": [
                {"name": "Kept", "rationale": "", "confidence": "high",
                 "files": [f["id"] for f in payload["files"]]}
            ]}), citations=[])

    out = nodes.propose_scheme(
        _deps(_emergent(batch_size=2), llm_client=FlakyLLM())
    )({"file_profiles": [_profile(p) for p in files]})
    placed = {str(path) for folder in out["scheme"] for path in folder.file_paths}
    assert placed == {str(p) for p in files}
    assert out["llm_metrics"]["retries"] >= 1
    assert out["llm_metrics"]["failedBatches"] == 0


# ── small-folder folding ────────────────────────────────────────────────────


def test_a_leaf_too_small_to_deserve_a_folder_folds_into_its_parent():
    scheme = [
        SchemeFolder("AI/Obscure Subfield", "", [Path("/f/1.pdf")]),
        SchemeFolder("AI", "", [Path("/f/2.pdf"), Path("/f/3.pdf")]),
    ]
    shaped = nodes._shape_taxonomy(_deps(_emergent(min_folder_size=2)), scheme)
    assert [f.name for f in shaped] == ["AI"]
    assert len(shaped[0].file_paths) == 3


def test_a_small_top_level_category_is_kept():
    """It has nowhere to fold into, and inventing a parent would be worse."""
    scheme = [SchemeFolder("Taxes", "", [Path("/f/1.pdf")])]
    shaped = nodes._shape_taxonomy(_deps(_emergent(min_folder_size=2)), scheme)
    assert [f.name for f in shaped] == ["Taxes"]
