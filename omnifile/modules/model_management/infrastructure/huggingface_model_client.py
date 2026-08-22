"""HuggingFace Hub adapter for IModelRegistry -- the "local" embedding
provider's model source (sentence-transformers models), as opposed to
Ollama's own registry (ollama_model_client.py). Same port, second adapter --
exactly what IModelRegistry's docstring anticipated.

Downloads land in huggingface_hub's own shared cache (~/.cache/huggingface/
hub by default, or $HF_HOME) via the same hf_hub_download() call
LocalEmbeddingService's SentenceTransformer(model_name) uses internally --
so a model pulled here is found already-cached, not re-downloaded, the
first time it's actually used for embedding.
"""
from __future__ import annotations

import fnmatch
from datetime import datetime, timezone
from typing import Callable

from omnifile.modules.model_management.contracts.model_registry import (
    IModelRegistry,
    InstalledModel,
    ModelRegistryError,
    PullProgress,
)

# Alternate-runtime export formats (ONNX/OpenVINO/TensorFlow/TorchScript/
# CoreML) that many HF repos ship alongside the plain PyTorch weights a
# sentence-transformers CPU/GPU load actually needs -- often the majority of
# a repo's total size (confirmed live: all-MiniLM-L6-v2 is ~92MB of files
# SentenceTransformer actually loads, out of ~977MB in the full repo).
# Skipping these is what keeps a "download this embedding model" click from
# silently pulling several hundred extra MB nothing here will ever load.
_IGNORE_PATTERNS = [
    "*.onnx", "onnx/*", "*.ot", "*.h5", "tf_model*", "rust_model*",
    "openvino/*", "*.msgpack", "*.tflite", "coreml/*", "*.mlpackage/**",
]


def _wanted_files(siblings) -> list[tuple[str, int]]:
    """(filename, size) pairs to actually download, filtered per
    _IGNORE_PATTERNS, and preferring safetensors over a duplicate
    pytorch_model.bin when both are present (the common case; the reverse
    doesn't happen in practice on the Hub)."""
    kept = [
        s for s in siblings
        if not any(fnmatch.fnmatch(s.rfilename, pat) for pat in _IGNORE_PATTERNS)
    ]
    names = {s.rfilename for s in kept}
    if any(n.endswith(".safetensors") for n in names) and "pytorch_model.bin" in names:
        kept = [s for s in kept if s.rfilename != "pytorch_model.bin"]
    return [(s.rfilename, s.size or 0) for s in kept]


class HuggingFaceModelClient(IModelRegistry):
    """No base_url/auth -- huggingface_hub resolves the public Hub itself and
    reads HF_TOKEN from the environment for any gated repo, same as every
    other tool built on this library."""

    def list_installed(self) -> list[InstalledModel]:
        from huggingface_hub import scan_cache_dir
        from huggingface_hub.errors import CacheNotFound

        try:
            cache_info = scan_cache_dir()
        except CacheNotFound:
            return []

        return [
            InstalledModel(
                name=repo.repo_id,
                size_bytes=repo.size_on_disk,
                digest="",  # HF cache has no single manifest digest the way Ollama does
                modified_at=datetime.fromtimestamp(
                    float(repo.last_modified), tz=timezone.utc
                ).isoformat(),
            )
            for repo in cache_info.repos
            if repo.repo_type == "model"
        ]

    def model_exists(self, name: str) -> bool:
        return any(m.name == name for m in self.list_installed())

    def pull(self, name: str, on_progress: Callable[[PullProgress], None]) -> None:
        from huggingface_hub import HfApi, hf_hub_download
        from huggingface_hub.errors import HfHubHTTPError, RepositoryNotFoundError

        api = HfApi()
        try:
            info = api.model_info(name, files_metadata=True)
        except RepositoryNotFoundError as exc:
            raise ModelRegistryError(
                f"'{name}' isn't a model on the Hugging Face Hub (or it's private)."
            ) from exc
        except HfHubHTTPError as exc:
            raise ModelRegistryError(
                f"Hugging Face Hub returned an error resolving '{name}': {exc}"
            ) from exc
        except Exception as exc:  # noqa: BLE001 - network/DNS/etc; not a bad name
            raise ModelRegistryError(
                f"Couldn't reach the Hugging Face Hub to resolve '{name}': {exc}"
            ) from exc

        files = _wanted_files(info.siblings)
        total_bytes = sum(size for _, size in files)
        completed_bytes = 0
        on_progress(PullProgress(status="downloading", total_bytes=total_bytes))

        try:
            for filename, size in files:
                hf_hub_download(repo_id=name, filename=filename)
                completed_bytes += size
                on_progress(
                    PullProgress(
                        status=f"downloading {filename}",
                        completed_bytes=completed_bytes,
                        total_bytes=total_bytes,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - reported through PullProgress.error, not raised past here
            progress = PullProgress(
                status="error",
                completed_bytes=completed_bytes,
                total_bytes=total_bytes,
                done=True,
                error=str(exc),
            )
            on_progress(progress)
            raise ModelRegistryError(str(exc)) from exc

        on_progress(
            PullProgress(
                status="success",
                completed_bytes=total_bytes,
                total_bytes=total_bytes,
                done=True,
            )
        )
