from __future__ import annotations

import pytest

from omnifile.modules.chunker.contracts.chunker import IChunker
from omnifile.modules.chunker.infrastructure import chunker as chunker_module
from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker
from omnifile.modules.config.schemas import ChunkData


class FakeSplitter:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def split_text(self, text: str) -> list[str]:
        return ["alpha", "beta"]


def test_chunker_base_class_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        IChunker()


def test_recursive_chunker_returns_chunk_data_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chunker_module, "RecursiveCharacterTextSplitter", FakeSplitter)

    chunker = RecursiveChunker(chunk_size=5, chunk_overlap=1)
    result = chunker.chunk("alpha beta", "job-1")

    assert result == [
        ChunkData(job_id="job-1", chunk_index=0, text="alpha", start_offset=0, end_offset=5),
        ChunkData(job_id="job-1", chunk_index=1, text="beta", start_offset=6, end_offset=10),
    ]
