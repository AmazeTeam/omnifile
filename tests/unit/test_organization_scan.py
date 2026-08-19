"""Recursive scan safety.

Recursion was previously unreachable from the API (AgentConfig.recursive was
False and no caller could override it). Turning it on is a one-line change and
a much larger behavioural one, so the guards that make descending safe are
pinned here.
"""
from __future__ import annotations

import os

import pytest

from omnifile.config.agent import AgentConfig
from omnifile.modules.agentic.application import nodes
from omnifile.modules.agentic.application.deps import AgentDeps
from omnifile.modules.agentic.infrastructure.in_memory_file_ops import InMemoryFileOps


def _deps(config=None) -> AgentDeps:
    return AgentDeps(config=config or AgentConfig(), file_ops=InMemoryFileOps())


def _scan(tmp_path, config=None, **state):
    return nodes.scan_folder(_deps(config))({"folder_path": str(tmp_path), **state})


def test_recursive_scan_finds_nested_files(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    nested = tmp_path / "sub" / "deeper"
    nested.mkdir(parents=True)
    (nested / "b.txt").write_text("x", encoding="utf-8")

    out = _scan(tmp_path, recursive=True)
    assert len(out["discovered_files"]) == 2
    assert "sub" in out["existing_folders"]
    assert "sub/deeper" in out["existing_folders"]


def test_non_recursive_scan_stays_at_the_top_level(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.txt").write_text("x", encoding="utf-8")

    out = _scan(tmp_path, recursive=False)
    assert [os.path.basename(f) for f in out["discovered_files"]] == ["a.txt"]


def test_excluded_directories_are_never_descended_into(tmp_path):
    """Organizing a folder containing a repo must not offer to reorganize it."""
    for name in ("node_modules", "__pycache__"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "junk.js").write_text("x", encoding="utf-8")
    (tmp_path / "real.pdf").write_text("x", encoding="utf-8")

    out = _scan(tmp_path, recursive=True)
    assert [os.path.basename(f) for f in out["discovered_files"]] == ["real.pdf"]
    assert out["existing_folders"] == []


def test_hidden_files_and_folders_are_skipped(tmp_path):
    (tmp_path / ".env").write_text("SECRET=1", encoding="utf-8")
    hidden = tmp_path / ".git"
    hidden.mkdir()
    (hidden / "config").write_text("x", encoding="utf-8")
    (tmp_path / "visible.txt").write_text("x", encoding="utf-8")

    out = _scan(tmp_path, recursive=True)
    assert [os.path.basename(f) for f in out["discovered_files"]] == ["visible.txt"]


def test_scan_depth_is_bounded(tmp_path):
    directory = tmp_path
    for level in range(6):
        directory = directory / f"L{level}"
    directory.mkdir(parents=True)
    (directory / "deep.txt").write_text("x", encoding="utf-8")

    out = _scan(tmp_path, AgentConfig(max_scan_depth=2), recursive=True)
    assert out["discovered_files"] == []


def test_file_cap_is_reported_not_silently_applied(tmp_path):
    for i in range(5):
        (tmp_path / f"f{i}.txt").write_text("x", encoding="utf-8")

    out = _scan(tmp_path, AgentConfig(max_files=2), recursive=True)
    assert len(out["discovered_files"]) == 2
    assert any("scan limit" in w for w in out["warnings"])


@pytest.mark.skipif(os.name == "nt", reason="directory symlinks need admin on Windows")
def test_a_symlink_loop_terminates(tmp_path):
    """rglob has no visited set: a symlink to an ancestor recurses until the
    file cap truncates it, producing a silently wrong list rather than an error."""
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "a.txt").write_text("x", encoding="utf-8")
    (sub / "loop").symlink_to(tmp_path, target_is_directory=True)

    out = _scan(tmp_path, recursive=True)
    assert [os.path.basename(f) for f in out["discovered_files"]] == ["a.txt"]


def test_an_unreadable_subdirectory_does_not_abort_the_scan(tmp_path, monkeypatch):
    """Skipping one directory loses part of the tree; failing loses all of it."""
    (tmp_path / "ok.txt").write_text("x", encoding="utf-8")
    blocked = tmp_path / "blocked"
    blocked.mkdir()

    real_iterdir = type(tmp_path).iterdir

    def fake_iterdir(self):
        if self.name == "blocked":
            raise PermissionError("denied")
        return real_iterdir(self)

    monkeypatch.setattr(type(tmp_path), "iterdir", fake_iterdir)
    out = _scan(tmp_path, recursive=True)
    assert [os.path.basename(f) for f in out["discovered_files"]] == ["ok.txt"]


def test_missing_folder_reports_an_error(tmp_path):
    out = _scan(tmp_path / "nope")
    assert out["discovered_files"] == []
    assert out["errors"]
