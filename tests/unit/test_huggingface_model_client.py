"""HuggingFaceModelClient -- the "local" embedding provider's IModelRegistry
adapter (routes/local_models.py). No real network calls: huggingface_hub's
own functions (scan_cache_dir/HfApi.model_info/hf_hub_download) are
monkeypatched at the point this module imports them, same reasoning
test_ollama_model_client.py gives for MockTransport over a real server --
but this client calls into a library, not raw httpx, so there's no request
transport layer to swap.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from omnifile.modules.model_management.contracts.model_registry import ModelRegistryError
from omnifile.modules.model_management.infrastructure.huggingface_model_client import (
    HuggingFaceModelClient,
    _wanted_files,
)


def _sibling(rfilename: str, size: int | None):
    return SimpleNamespace(rfilename=rfilename, size=size)


# ── _wanted_files (pure, no network) ───────────────────────────────────────


def test_wanted_files_ignores_alternate_runtime_formats():
    siblings = [
        _sibling("config.json", 100),
        _sibling("pytorch_model.bin", 1000),
        _sibling("onnx/model.onnx", 5000),
        _sibling("openvino/openvino_model.bin", 5000),
        _sibling("rust_model.ot", 5000),
        _sibling("tf_model.h5", 5000),
    ]
    kept = {name for name, _ in _wanted_files(siblings)}
    assert kept == {"config.json", "pytorch_model.bin"}


def test_wanted_files_prefers_safetensors_over_duplicate_pytorch_bin():
    siblings = [
        _sibling("config.json", 100),
        _sibling("model.safetensors", 1000),
        _sibling("pytorch_model.bin", 1000),
    ]
    kept = {name for name, _ in _wanted_files(siblings)}
    assert kept == {"config.json", "model.safetensors"}


def test_wanted_files_keeps_pytorch_bin_when_no_safetensors_present():
    siblings = [
        _sibling("config.json", 100),
        _sibling("pytorch_model.bin", 1000),
    ]
    kept = {name for name, _ in _wanted_files(siblings)}
    assert kept == {"config.json", "pytorch_model.bin"}


def test_wanted_files_treats_missing_size_as_zero():
    siblings = [_sibling("config.json", None)]
    assert _wanted_files(siblings) == [("config.json", 0)]


# ── list_installed / model_exists ──────────────────────────────────────────


def test_list_installed_filters_to_model_repos(monkeypatch):
    fake_repos = [
        SimpleNamespace(
            repo_id="sentence-transformers/all-MiniLM-L6-v2",
            repo_type="model",
            size_on_disk=1000,
            last_modified=1_700_000_000.0,
        ),
        SimpleNamespace(
            repo_id="some/dataset", repo_type="dataset", size_on_disk=500, last_modified=1_700_000_000.0
        ),
    ]
    monkeypatch.setattr(
        "huggingface_hub.scan_cache_dir",
        lambda: SimpleNamespace(repos=fake_repos),
    )

    installed = HuggingFaceModelClient().list_installed()
    assert len(installed) == 1
    assert installed[0].name == "sentence-transformers/all-MiniLM-L6-v2"
    assert installed[0].size_bytes == 1000
    assert installed[0].modified_at is not None


def test_list_installed_returns_empty_when_cache_absent(monkeypatch):
    from huggingface_hub.errors import CacheNotFound

    def _raise():
        raise CacheNotFound("no cache", cache_dir="/nowhere")

    monkeypatch.setattr("huggingface_hub.scan_cache_dir", _raise)
    assert HuggingFaceModelClient().list_installed() == []


def test_model_exists_true_and_false(monkeypatch):
    fake_repos = [
        SimpleNamespace(
            repo_id="sentence-transformers/all-MiniLM-L6-v2",
            repo_type="model",
            size_on_disk=1000,
            last_modified=1_700_000_000.0,
        ),
    ]
    monkeypatch.setattr(
        "huggingface_hub.scan_cache_dir",
        lambda: SimpleNamespace(repos=fake_repos),
    )
    client = HuggingFaceModelClient()
    assert client.model_exists("sentence-transformers/all-MiniLM-L6-v2") is True
    assert client.model_exists("sentence-transformers/all-mpnet-base-v2") is False


# ── pull ────────────────────────────────────────────────────────────────────


def test_pull_reports_progress_for_each_file_then_success(monkeypatch):
    siblings = [_sibling("config.json", 100), _sibling("model.safetensors", 900)]
    monkeypatch.setattr(
        "huggingface_hub.HfApi.model_info",
        lambda self, name, files_metadata=False: SimpleNamespace(siblings=siblings),
    )
    downloaded: list[str] = []
    monkeypatch.setattr(
        "huggingface_hub.hf_hub_download",
        lambda repo_id, filename: downloaded.append(filename),
    )

    events = []
    HuggingFaceModelClient().pull("org/model", on_progress=events.append)

    assert downloaded == ["config.json", "model.safetensors"]
    assert events[0].status == "downloading"
    assert events[0].total_bytes == 1000
    assert events[-1].done is True
    assert events[-1].status == "success"
    assert events[-1].completed_bytes == 1000
    # Monotonically increasing completed_bytes, ending at the true total.
    assert [e.completed_bytes for e in events] == sorted(e.completed_bytes for e in events)


def test_pull_raises_registry_error_for_unknown_repo(monkeypatch):
    from huggingface_hub.errors import RepositoryNotFoundError

    def _raise(self, name, files_metadata=False):
        raise RepositoryNotFoundError("not found")

    monkeypatch.setattr("huggingface_hub.HfApi.model_info", _raise)

    with pytest.raises(ModelRegistryError, match="isn't a model"):
        HuggingFaceModelClient().pull("nonexistent/model", on_progress=lambda p: None)


def test_pull_reports_error_progress_when_a_download_fails(monkeypatch):
    siblings = [_sibling("config.json", 100), _sibling("model.safetensors", 900)]
    monkeypatch.setattr(
        "huggingface_hub.HfApi.model_info",
        lambda self, name, files_metadata=False: SimpleNamespace(siblings=siblings),
    )

    def _fail(repo_id, filename):
        raise ConnectionError("network blip")

    monkeypatch.setattr("huggingface_hub.hf_hub_download", _fail)

    events = []
    with pytest.raises(ModelRegistryError):
        HuggingFaceModelClient().pull("org/model", on_progress=events.append)

    assert events[-1].done is True
    assert events[-1].error == "network blip"


def test_pull_skips_ignored_files_when_computing_total(monkeypatch):
    siblings = [_sibling("config.json", 100), _sibling("onnx/model.onnx", 99_999)]
    monkeypatch.setattr(
        "huggingface_hub.HfApi.model_info",
        lambda self, name, files_metadata=False: SimpleNamespace(siblings=siblings),
    )
    downloaded: list[str] = []
    monkeypatch.setattr(
        "huggingface_hub.hf_hub_download",
        lambda repo_id, filename: downloaded.append(filename),
    )

    events = []
    HuggingFaceModelClient().pull("org/model", on_progress=events.append)

    assert downloaded == ["config.json"]
    assert events[0].total_bytes == 100
