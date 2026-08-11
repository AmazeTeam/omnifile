from __future__ import annotations

import re
from typing import TYPE_CHECKING

from omnifile.modules.chunker.contracts.chunker import IChunker
from omnifile.modules.shared.schemas import ChunkData

if TYPE_CHECKING:
    from langchain_text_splitters import RecursiveCharacterTextSplitter

# Matches a markdown ATX heading line ("# Title", "## Title", ...). Used to
# attribute each chunk to the nearest heading that precedes it, so retrieval
# results can show "section: Installation" instead of just a bare chunk.
_HEADING = re.compile(r"^#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


class RecursiveChunker(IChunker):
    """Splits text into overlapping chunks, structure-aware where the input
    provides structure to be aware of:

    - Markdown headings are preferred split points (added to the separator
      hierarchy ahead of blank lines/sentences/words), and each chunk is
      attributed to the nearest heading that precedes it as ``section_title``
      -- None if the text has no headings (plain text, a PDF page, ...).
    - ``page_number`` is deliberately NOT set here: a chunker only ever sees
      one page/slide's text at a time (see stage_workers.ExtractionWorker,
      which now chunks per-page/slide instead of one join of the whole
      document), so attributing a page number is the caller's job, not the
      chunker's -- it has no way to know which page this text came from.
    """

    def __init__(self, chunk_size: int = 512, chunk_overlap: int = 128):
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    def chunk(self, text: str, job_id: str) -> list[ChunkData]:
        # Imported here, not at module level: `langchain_text_splitters` took
        # ~10s to import in testing, and a module-level import would pay that
        # synchronously at app startup the moment build_text_indexing_engine
        # constructs a RecursiveChunker, unrelated to any embedding-model
        # load. Deferred to first real chunk() call instead -- module imports
        # are cached, so this only costs once.
        from langchain_text_splitters import RecursiveCharacterTextSplitter

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            length_function=len,
            # Markdown headings first (keeps a section's content together and
            # gives _nearest_heading a clean line to anchor on), then blank
            # lines, single newlines, spaces, and finally hard character
            # splits as a last resort.
            separators=["\n# ", "\n## ", "\n### ", "\n\n", "\n", " ", ""],
        )

        pieces = splitter.split_text(text)
        headings = list(_HEADING.finditer(text))

        chunks = []
        search_from = 0
        for i, piece in enumerate(pieces):
            start = text.find(piece, search_from)
            if start == -1:
                # The splitter can normalise whitespace in a piece (rare), so
                # the exact substring may not be found from the last cursor
                # position; fall back to a first-occurrence search rather
                # than silently mis-tracking the cursor for every piece after.
                start = text.find(piece)
            if start == -1:
                start = search_from  # last resort: never go backwards
            end = start + len(piece)
            search_from = end

            chunks.append(ChunkData(
                job_id=job_id,
                chunk_index=i,
                text=piece,
                start_offset=start,
                end_offset=end,
                section_title=self._nearest_heading(headings, start),
            ))
        return chunks

    @staticmethod
    def _nearest_heading(headings: list[re.Match], offset: int) -> str | None:
        """The text of the last heading starting at or before ``offset``, if any."""
        title = None
        for match in headings:
            if match.start() > offset:
                break
            title = match.group(1).strip()
        return title
