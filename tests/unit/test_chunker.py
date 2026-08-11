from __future__ import annotations

import pytest

from omnifile.modules.chunker.contracts.chunker import IChunker
from omnifile.modules.chunker.infrastructure.chunker import RecursiveChunker
from omnifile.modules.shared.schemas import ChunkData


class FakeSplitter:
    def __init__(self, *args, **kwargs) -> None:
        pass

    def split_text(self, text: str) -> list[str]:
        return ["alpha", "beta"]


def test_chunker_base_class_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        IChunker()


def test_recursive_chunker_returns_chunk_data_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    # Patched at its source (langchain_text_splitters.RecursiveCharacterTextSplitter),
    # not as a chunker module attribute: the import now lives inside chunk() (deferred to
    # first real call, see chunker.py) rather than at module level, so there is no such
    # attribute to patch there anymore.
    import langchain_text_splitters

    monkeypatch.setattr(langchain_text_splitters, "RecursiveCharacterTextSplitter", FakeSplitter)

    chunker = RecursiveChunker(chunk_size=5, chunk_overlap=1)
    result = chunker.chunk("alpha beta", "job-1")

    assert result == [
        ChunkData(job_id="job-1", chunk_index=0, text="alpha", start_offset=0, end_offset=5),
        ChunkData(job_id="job-1", chunk_index=1, text="beta", start_offset=6, end_offset=10),
    ]


# ── Structure-aware chunking (real splitter, no monkeypatch) ──────────────


def test_chunks_are_attributed_to_the_nearest_preceding_markdown_heading() -> None:
    text = (
        "# Introduction\n\n"
        "This section explains the project setup and goals in enough detail "
        "to fill a whole chunk on its own without much overlap left over.\n\n"
        "## Installation\n\n"
        "Run pip install to get started, then configure your environment "
        "variables before launching the application for the first time."
    )
    chunker = RecursiveChunker(chunk_size=80, chunk_overlap=0)
    chunks = chunker.chunk(text, "job-md")

    assert len(chunks) > 1
    intro_chunk = next(c for c in chunks if "project setup" in c.text)
    install_chunk = next(c for c in chunks if "pip install" in c.text)
    assert intro_chunk.section_title == "Introduction"
    assert install_chunk.section_title == "Installation"


def test_chunk_with_no_heading_has_no_section_title() -> None:
    chunker = RecursiveChunker(chunk_size=512, chunk_overlap=0)
    chunks = chunker.chunk("Plain text with no markdown structure at all.", "job-plain")
    assert all(c.section_title is None for c in chunks)


def test_offsets_do_not_collide_when_chunk_text_repeats() -> None:
    """Regression test: _find_offset() used to always return the position of
    the FIRST occurrence of a chunk's text, so a repeated header/boilerplate
    chunk got the same (wrong) offset every time it recurred."""
    repeated = "Copyright Notice. All rights reserved."
    text = f"{repeated}\n\n{'filler ' * 40}\n\n{repeated}"
    chunker = RecursiveChunker(chunk_size=60, chunk_overlap=0)
    chunks = chunker.chunk(text, "job-repeat")

    matches = [c for c in chunks if c.text == repeated]
    assert len(matches) == 2
    assert matches[0].start_offset != matches[1].start_offset
    assert matches[1].start_offset > matches[0].start_offset
