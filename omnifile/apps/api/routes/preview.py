"""GET /preview/page -- renders one page of an indexed document, with the
passage a citation points at highlighted on it.

Why this is a server concern: locating a passage inside a PDF needs both a page
renderer (pymupdf, already a dependency of the extractor) and the stored chunk
text, and neither belongs in a client. It also cannot be delegated to the
platform: handing a path to the OS PDF viewer opens page one with nothing
marked, and no external viewer can be asked reliably to open at a given page
*and* highlight a specific sentence.

The response is an image rather than JSON so the UI can point an <img> at this
URL directly -- no fetch, no blob juggling, and the browser caches it.

Only documents already in the index can be rendered: the path is checked
against permanent metadata before anything is opened, so this route cannot be
used to read arbitrary files off the machine.

Cloud has no equivalent yet -- a tenant's files live in object storage rather
than on a local path, so resolving them needs a different lookup than the
metadata-path check below.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from omnifile.apps.api.dependencies import get_chunk_store, get_metadata_db

if TYPE_CHECKING:
    from omnifile.modules.metadata_storage.contracts.chunk_store import ChunkStore
    from omnifile.modules.metadata_storage.contracts.metadata_db import MetadataDB

logger = logging.getLogger(__name__)

router = APIRouter()

# Readable body text on a normal screen without making each page megabytes.
_DPI = 130

# Translucent amber: legible over black body text, and distinct from the blue
# the UI uses for its own selection state.
_HIGHLIGHT_RGB = (1.0, 0.85, 0.2)
_HIGHLIGHT_OPACITY = 0.38

# A stored chunk is several sentences and often spans a page break, so
# searching for it verbatim finds nothing. Matching falls back to
# progressively shorter leading fragments instead.
_FRAGMENT_LENGTHS = (240, 160, 90, 45)
_MIN_FRAGMENT = 12


@router.get("/preview/page")
def preview_page(
    path: str = Query(..., description="Absolute path of an indexed document"),
    page: int = Query(1, ge=1, description="1-based page number"),
    job_id: Optional[str] = Query(None, alias="jobId"),
    vector_id: Optional[int] = Query(None, alias="vectorId"),
    text: Optional[str] = Query(None, description="Passage to highlight"),
    metadata_db: "MetadataDB" = Depends(get_metadata_db),
    chunk_store: "ChunkStore" = Depends(get_chunk_store),
) -> Response:
    """Render one page as a PNG with the cited passage highlighted.

    The passage is located from whatever the caller can identify it by,
    strongest first: an explicit ``text``, then ``jobId`` + ``page``, then an
    exact ``vectorId``.

    Browser callers should use ``jobId``: a vector id is a 64-bit integer, and
    JavaScript silently rounds those past 2**53 -- ``6633491387699310345``
    arrives as ``6633491387699311000``, matches no chunk, and the page renders
    with nothing highlighted. ``jobId`` is a string and survives the trip, so
    it is the reliable identifier from a UI. ``vectorId`` stays supported for
    callers that can carry an exact integer.

    ``X-Page``, ``X-Page-Count`` and ``X-Highlights`` report what was actually
    rendered, so the UI can offer page navigation and can say when a passage
    could not be located rather than showing an unmarked page silently.
    """
    document = Path(path)
    _authorise(metadata_db, document)

    passage = text or ""
    target_page = page

    if not passage and vector_id is not None:
        resolved_text, resolved_page = _chunk_for(chunk_store, vector_id)
        passage = resolved_text
        # The chunk's own page beats whatever the caller guessed.
        if resolved_page:
            target_page = resolved_page

    if not passage and job_id:
        passage = _chunk_on_page(chunk_store, job_id, target_page)

    try:
        import pymupdf
    except ImportError as exc:  # pragma: no cover - declared dependency
        raise HTTPException(status_code=500, detail="PDF rendering is unavailable.") from exc

    try:
        with _as_pdf(pymupdf, document) as doc:
            if doc.page_count == 0:
                raise HTTPException(
                    status_code=400,
                    detail="This document has no pages OmniFile can render.",
                )
            index = max(0, min(target_page - 1, doc.page_count - 1))
            rendered = doc[index]
            hits = _highlight(rendered, passage)

            # A stored page number is only a hint. It is exact for PDFs, but
            # for the office formats MuPDF also renders it is not even the
            # same scale: a 75-page .pptx indexes as pages 1..248, because the
            # extractor paginates its own way. Clamping such a number lands on
            # the last page and shows the reader something unrelated. When the
            # passage isn't where it was supposed to be, go and find it.
            if not hits and passage:
                found = _page_containing(doc, passage)
                if found is not None and found != index:
                    index = found
                    rendered = doc[index]
                    hits = _highlight(rendered, passage)

            png = rendered.get_pixmap(dpi=_DPI).tobytes("png")
            total = doc.page_count
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - surfaced to the client as a 500
        logger.exception("Could not render page %d of %s", target_page, document)
        raise HTTPException(status_code=500, detail=f"Couldn't render that page: {exc}") from exc

    logger.info(
        "Rendered %s page %d/%d (%d highlight(s)).", document.name, index + 1, total, hits
    )
    return Response(
        content=png,
        media_type="image/png",
        headers={
            "X-Page": str(index + 1),
            "X-Page-Count": str(total),
            "X-Highlights": str(hits),
            # Same page for the same citation always renders identically, and
            # the URL carries every input, so let the browser keep it.
            "Cache-Control": "private, max-age=3600",
        },
    )


def _authorise(metadata_db: "MetadataDB", document: Path) -> None:
    """Refuse anything that is not an indexed document.

    One 404 covers both "never indexed" and "no longer on disk", so probing
    the filesystem through this route tells a caller nothing it did not
    already know.
    """
    if not metadata_db.list_job_ids_by_path_prefix(str(document)):
        logger.warning("Preview refused for unindexed path: %s", document)
        raise HTTPException(status_code=404, detail="That document is not in the index.")
    if not document.exists():
        raise HTTPException(
            status_code=404, detail="That file is no longer where it was indexed."
        )


def _chunk_for(chunk_store: "ChunkStore", vector_id: int) -> tuple[str, Optional[int]]:
    """Resolve a citation's vector id to its stored text and page."""
    try:
        records = chunk_store.get_by_vector_ids([vector_id])
    except Exception:  # noqa: BLE001 - a page without a highlight still helps
        logger.warning("Could not resolve chunk %s", vector_id, exc_info=True)
        return "", None
    if not records:
        return "", None
    return (records[0].text or ""), records[0].page_number


def _chunk_on_page(chunk_store: "ChunkStore", job_id: str, page: int) -> str:
    """Text of the chunk stored for ``job_id`` on ``page``.

    A page usually holds one chunk; where it holds several, the longest is
    used, since that is the one most likely to contain the sentence the
    answer drew on.
    """
    try:
        vector_ids = chunk_store.get_vector_ids_by_job(job_id)
        if not vector_ids:
            return ""
        records = chunk_store.get_by_vector_ids(vector_ids)
    except Exception:  # noqa: BLE001 - a page without a highlight still helps
        logger.warning("Could not read chunks for job %s", job_id, exc_info=True)
        return ""

    on_page = [r for r in records if r.page_number == page and (r.text or "").strip()]
    if not on_page:
        return ""
    return max(on_page, key=lambda r: len(r.text or "")).text or ""


@contextmanager
def _as_pdf(pymupdf, document: Path):
    """Open ``document``, as PDF, whatever it started as.

    MuPDF renders .pptx and .docx happily, but highlighting is a PDF-only
    feature: ``add_highlight_annot`` on anything else raises "is no PDF". A
    .pptx therefore rendered, found its text, located every box -- and drew
    none of them, so the reader got a slide with nothing marked and no
    indication why. Converting first costs one pass and makes the annotation
    layer available for every format the extractor accepts.
    """
    source = pymupdf.open(str(document))
    if source.is_pdf:
        try:
            yield source
        finally:
            source.close()
        return

    try:
        converted = pymupdf.open("pdf", source.convert_to_pdf())
    finally:
        source.close()
    try:
        yield converted
    finally:
        converted.close()


def _page_containing(doc, passage: str) -> "int | None":
    """Index of the first page whose text contains ``passage``, or ``None``.

    Only reached when the stored page number did not pan out, so the cost is
    paid on the documents that need it rather than on every render. Searching
    is done on a short leading fragment: the whole chunk rarely falls on one
    page, and a fragment that does is enough to identify it.
    """
    fragment = " ".join((passage or "").split())[: _FRAGMENT_LENGTHS[-1]].strip()
    if len(fragment) < _MIN_FRAGMENT:
        return None
    for number in range(doc.page_count):
        try:
            if doc[number].search_for(fragment):
                return number
        except Exception:  # noqa: BLE001 - a page that can't be searched isn't a match
            continue
    return None


def _highlight(page, passage: str) -> int:
    """Mark ``passage`` on ``page``; returns how many boxes were drawn.

    ``0`` means the passage could not be located -- the page still renders,
    just unmarked.
    """
    cleaned = " ".join((passage or "").split())
    if not cleaned:
        return 0

    for length in _FRAGMENT_LENGTHS:
        fragment = cleaned[:length].strip()
        if len(fragment) < _MIN_FRAGMENT:
            continue
        try:
            rects = page.search_for(fragment)
        except Exception:  # noqa: BLE001 - try a shorter fragment
            rects = []

        # search_for returns a box per line, and on some pages one of them
        # comes back degenerate -- a zero-width rect where a line wraps.
        # add_highlight_annot rejects those with "bad quads entry", which used
        # to abort the whole render: page 33 of a 44-page deck failed outright
        # while six perfectly good boxes sat in the same list. Drop the
        # unusable ones and keep going.
        usable = [r for r in rects if not r.is_empty and not r.is_infinite]
        if not usable:
            continue

        drawn = 0
        for rect in usable:
            try:
                annotation = page.add_highlight_annot(rect)
                annotation.set_colors(stroke=_HIGHLIGHT_RGB)
                annotation.set_opacity(_HIGHLIGHT_OPACITY)
                annotation.update()
                drawn += 1
            except Exception:  # noqa: BLE001 - one bad box must not lose the page
                logger.warning("Skipped an unhighlightable box on page %s", page.number + 1)
        if drawn:
            return drawn
    return 0
