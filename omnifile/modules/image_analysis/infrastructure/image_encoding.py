"""Turn an image file into the base64 ``data:`` URL an OpenAI-compatible vision
message expects, downscaling oversized images first so requests stay bounded.
Kept apart from the VLM client so the encoding is unit-testable without a model.
"""
from __future__ import annotations

import base64
from pathlib import Path

from PIL import Image


def encode_image_data_url(image_path: Path, max_edge: int = 1536) -> str:
    """Load ``image_path``, downscale so its longest edge is <= ``max_edge``
    (when > 0), and return a ``data:image/...;base64,`` URL.

    Everything is re-encoded to JPEG (photographs dominate and JPEG keeps the
    payload small); images with transparency are flattened onto white so the
    mode is always RGB.
    """
    with Image.open(image_path) as img:
        img = _flatten_to_rgb(img)
        if max_edge and max(img.size) > max_edge:
            img.thumbnail((max_edge, max_edge))
        from io import BytesIO

        buffer = BytesIO()
        img.save(buffer, format="JPEG", quality=85)

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _flatten_to_rgb(img: "Image.Image") -> "Image.Image":
    if img.mode == "RGB":
        return img
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    return img.convert("RGB")
