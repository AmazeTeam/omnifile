import pytest
from datetime import datetime
from pathlib import Path
from omnifile.modules.discoverer.infrastructure.discoverer import File_Discoverer
from omnifile.modules.discoverer.infrastructure import discoverer as discoverer_module


def make_file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("sample content")
    return path


@pytest.fixture
def sample_tree(tmp_path: Path) -> dict[str, Path]:
    files = {
        "pdf": make_file(tmp_path / "document.pdf"),
        "txt": make_file(tmp_path / "notes.txt"),
        "png": make_file(tmp_path / "image.png"),
        "hidden_file": make_file(tmp_path / ".hidden.txt"),
        "sub_pdf": make_file(tmp_path / "projects" / "project_doc.pdf"),
        "ignored_pdf": make_file(tmp_path / "node_modules" / "package_doc.pdf"),
        "hidden_dir_pdf": make_file(tmp_path / ".secret" / "secret_doc.pdf"),
        "custom_ignored_pdf": make_file(tmp_path / "archive" / "archive_doc.pdf"),
    }
    return files


def test_discover_path_recursively_returns_supported_files(sample_tree: dict[str, Path], tmp_path: Path) -> None:
    discoverer = File_Discoverer()

    results = list(discoverer.discover_path(tmp_path, recursive=True))

    assert {item.path for item in results} == {
        sample_tree["pdf"].resolve(),
        sample_tree["txt"].resolve(),
        sample_tree["png"].resolve(),  # images are indexed (standalone image jobs)
        sample_tree["hidden_file"].resolve(),
        sample_tree["sub_pdf"].resolve(),
        sample_tree["custom_ignored_pdf"].resolve(),
    }


def test_discover_path_non_recursive_skips_subdirectories(sample_tree: dict[str, Path], tmp_path: Path) -> None:
    discoverer = File_Discoverer()

    results = list(discoverer.discover_path(tmp_path, recursive=False))

    assert {item.path for item in results} == {
        sample_tree["pdf"].resolve(),
        sample_tree["txt"].resolve(),
        sample_tree["png"].resolve(),  # images are indexed (standalone image jobs)
        sample_tree["hidden_file"].resolve(),
    }


def test_discover_path_ignores_hidden_files_and_directories(sample_tree: dict[str, Path], tmp_path: Path) -> None:
    discoverer = File_Discoverer()

    results = list(discoverer.discover_path(tmp_path, recursive=True))
    discovered_paths = {item.path for item in results}

    assert sample_tree["hidden_dir_pdf"].resolve() not in discovered_paths
    assert sample_tree["hidden_file"].resolve() in discovered_paths


def test_discover_path_allows_hidden_entries_when_configured(sample_tree: dict[str, Path], tmp_path: Path) -> None:
    discoverer = File_Discoverer(ignore_hidden=False)

    results = list(discoverer.discover_path(tmp_path, recursive=True))
    discovered_paths = {item.path for item in results}

    assert sample_tree["hidden_file"].resolve() in discovered_paths
    assert sample_tree["hidden_dir_pdf"].resolve() in discovered_paths


def test_discover_path_ignores_configured_directories(sample_tree: dict[str, Path], tmp_path: Path) -> None:
    discoverer = File_Discoverer(ignored_directories={"projects", "archive"})

    results = list(discoverer.discover_path(tmp_path, recursive=True))
    discovered_paths = {item.path for item in results}

    assert sample_tree["sub_pdf"].resolve() not in discovered_paths
    assert sample_tree["custom_ignored_pdf"].resolve() not in discovered_paths
    assert sample_tree["pdf"].resolve() in discovered_paths


def test_discover_path_uses_custom_supported_extensions(sample_tree: dict[str, Path], tmp_path: Path) -> None:
    discoverer = File_Discoverer(supported_extensions={"png"})

    results = list(discoverer.discover_path(tmp_path, recursive=True))

    assert [item.path for item in results] == [sample_tree["png"].resolve()]


def test_discover_path_raises_for_missing_path(tmp_path: Path) -> None:
    discoverer = File_Discoverer()

    with pytest.raises(FileNotFoundError):
        list(discoverer.discover_path(tmp_path / "missing"))


def test_discover_path_accepts_a_single_supported_file(tmp_path: Path) -> None:
    """A file path yields just that file -- what lets a caller index an explicit
    selection of documents instead of a whole folder."""
    discoverer = File_Discoverer()
    file_path = make_file(tmp_path / "standalone.pdf")

    discovered = list(discoverer.discover_path(file_path))

    assert [meta.path for meta in discovered] == [file_path.resolve()]


def test_discover_path_skips_a_single_unsupported_file(tmp_path: Path) -> None:
    """Same rule as a directory walk: an unsupported extension is skipped, not
    an error."""
    discoverer = File_Discoverer()
    file_path = make_file(tmp_path / "notes.xyz")

    assert list(discoverer.discover_path(file_path)) == []


def test_get_metadata_returns_expected_fields_for_a_real_file(tmp_path: Path) -> None:
    discoverer = File_Discoverer()
    file_path = make_file(tmp_path / "report.pdf")

    metadata = discoverer.get_metadata(file_path)

    assert metadata.path == file_path
    assert metadata.name == "report"
    assert metadata.extension == "pdf"
    assert metadata.size_bytes == file_path.stat().st_size
    assert isinstance(metadata.created_at, datetime)
    assert isinstance(metadata.last_modified, datetime)


def test_get_metadata_returns_none_fields_when_stat_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    discoverer = File_Discoverer()
    file_path = make_file(tmp_path / "broken.pdf")

    def fail_stat(_: Path) -> None:
        raise OSError("stat failed")

    monkeypatch.setattr(discoverer_module.os, "stat", fail_stat)

    metadata = discoverer.get_metadata(file_path)

    assert metadata.path == file_path
    assert metadata.name is None
    assert metadata.extension is None
    assert metadata.size_bytes is None
    assert metadata.created_at is None
    assert metadata.last_modified is None
