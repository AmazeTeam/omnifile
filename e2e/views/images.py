"""Images view — the images OmniFile understood, with the VLM's caption + text.

Shows both images embedded in documents (pulled out of PDFs/PPTX) and standalone
image files, each with the searchable text the VLM produced. This is the visual
counterpart to the chunk browser: the index stores the VLM *text*, and this page
puts that text back next to the picture it came from.
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from e2e.lib import components as C


def render(components: dict) -> None:
    st.markdown("## 🖼 Images")
    st.caption("Every indexed image and what the VLM extracted from it (caption + "
               "transcription). Embedded images were pulled out of documents; "
               "standalone images are image files you indexed directly.")

    images = C.list_images(components)
    if not images:
        st.info("No images indexed yet. On the **Search** page, index a folder that "
                "contains image files, or PDFs/PPTX with pictures inside them.")
        return

    with_text = [im for im in images if im["text"]]
    st.markdown(
        f"**{len(images)} image(s)** · {len(with_text)} produced searchable text · "
        f"{len(images) - len(with_text)} skipped (decorative or failed)"
    )
    only_searchable = st.checkbox("Only show images with searchable content", value=False)
    shown = with_text if only_searchable else images

    per_row = 2
    for start in range(0, len(shown), per_row):
        for col, im in zip(st.columns(per_row), shown[start:start + per_row]):
            with col, st.container(border=True):
                thumb = im["thumb"]
                if thumb and Path(thumb).exists():
                    st.image(thumb, use_container_width=True)
                else:
                    st.caption("(image file no longer on disk)")

                where = im["kind"]
                if im["page"] is not None:
                    where += f" · page {im['page']}"
                where += f" · image #{im['image_index']}"
                st.markdown(f"**{im['parent']}**")
                st.caption(f"{where} · status: {im['status']}")

                if im["text"]:
                    st.write(im["text"])
                else:
                    st.caption("No searchable text — the VLM judged it decorative, "
                               "or analysis failed, so nothing was indexed for it.")
