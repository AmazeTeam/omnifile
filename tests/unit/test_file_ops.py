"""LocalFileOps: the agent's only mutating capability. Real disk, tmp_path only."""
from __future__ import annotations

import pytest

from omnifile.modules.agentic.infrastructure.local_file_ops import LocalFileOps


@pytest.fixture
def ops() -> LocalFileOps:
    return LocalFileOps()


def test_move_relocates_the_file(ops, tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("hello", encoding="utf-8")
    dst = tmp_path / "sub" / "a.txt"

    ops.move(src, dst)

    assert not src.exists()
    assert dst.read_text(encoding="utf-8") == "hello"


def test_move_creates_missing_parent_dirs(ops, tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("x", encoding="utf-8")
    dst = tmp_path / "deep" / "nested" / "a.txt"

    ops.move(src, dst)

    assert dst.exists()


def test_move_refuses_to_overwrite(ops, tmp_path):
    src = tmp_path / "a.txt"
    src.write_text("new", encoding="utf-8")
    dst = tmp_path / "b.txt"
    dst.write_text("existing", encoding="utf-8")

    with pytest.raises(FileExistsError):
        ops.move(src, dst)

    # Neither file was touched.
    assert src.read_text(encoding="utf-8") == "new"
    assert dst.read_text(encoding="utf-8") == "existing"


def test_move_missing_source_raises(ops, tmp_path):
    with pytest.raises(FileNotFoundError):
        ops.move(tmp_path / "nope.txt", tmp_path / "out.txt")


def test_unique_destination_is_identity_when_free(ops, tmp_path):
    dst = tmp_path / "report.pdf"
    assert ops.unique_destination(dst) == dst


def test_unique_destination_avoids_collision(ops, tmp_path):
    taken = tmp_path / "report.pdf"
    taken.write_text("1", encoding="utf-8")

    resolved = ops.unique_destination(taken)

    assert resolved == tmp_path / "report (2).pdf"
    assert not resolved.exists()


def test_unique_destination_skips_multiple_collisions(ops, tmp_path):
    (tmp_path / "report.pdf").write_text("1", encoding="utf-8")
    (tmp_path / "report (2).pdf").write_text("2", encoding="utf-8")

    assert ops.unique_destination(tmp_path / "report.pdf") == tmp_path / "report (3).pdf"


def test_move_then_undo_restores_layout(ops, tmp_path):
    """The undo pattern: a reversed move puts the file back."""
    src = tmp_path / "a.txt"
    src.write_text("data", encoding="utf-8")
    dst = tmp_path / "sub" / "a.txt"

    ops.move(src, dst)
    ops.move(dst, src)  # reverse

    assert src.exists()
    assert not dst.exists()


def test_ensure_dir_is_idempotent(ops, tmp_path):
    d = tmp_path / "x" / "y"
    ops.ensure_dir(d)
    ops.ensure_dir(d)  # no error on second call
    assert d.is_dir()
