"""OpenAI-compatible vision-language client.

One VLM call per image returns a caption, a verbatim text transcription, and an
``indexable`` judgement, as JSON. Mirrors generation/infrastructure/
openai_compatible.py (same ``openai`` SDK, same base_url swap between Groq and a
local server) but sends the vision "list of parts" message content and asks for
a structured JSON object back.

Multiple API keys: a benchmark run makes many more VLM calls than a single Groq
key's rate limit allows, so this client round-robins every call (including
retries) across every key in ``ImageAnalysisConfig.resolved_api_keys()`` via
``KeyRotator``. With one key configured this degenerates to always using it --
existing single-key setups are unaffected.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING

from omnifile.modules.image_analysis.contracts.vision_client import IVisionClient
from omnifile.modules.image_analysis.infrastructure.image_encoding import (
    encode_image_data_url,
)
from omnifile.modules.image_analysis.infrastructure.key_rotation import KeyRotator
from omnifile.modules.shared.schemas import ImageAnalysis

if TYPE_CHECKING:
    from omnifile.config.image_analysis import ImageAnalysisConfig

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You are an image-understanding engine for a document search system. "
    "You will be shown one image and must return a single JSON object with "
    "exactly these keys:\n"
    '  "caption": a concise, factual description of what the image shows.\n'
    '  "text": a verbatim transcription of ALL readable text in the image '
    "(screenshots, tables, labelled diagrams, signs). Preserve reading order; "
    "render tables row by row. Empty string if there is no readable text.\n"
    '  "indexable": true if the image carries meaningful, searchable content; '
    "false for purely decorative images (logos, icons, bullets, dividers, "
    "solid-colour backgrounds).\n"
    "Return ONLY the JSON object, no prose, no code fences."
)

_USER_PROMPT = "Analyse this image and return the JSON object."


class OpenAICompatibleVisionClient(IVisionClient):
    """Talks to any OpenAI-compatible vision endpoint (Groq, local server, ...)."""

    def __init__(self, config: "ImageAnalysisConfig") -> None:
        # Imported lazily so the openai package is only needed when this adapter
        # is actually constructed (tests inject a fake client instead).
        from openai import OpenAI

        self._config = config
        keys = config.resolved_api_keys()
        # One real OpenAI client per key (same base_url/timeout), rotated by
        # KeyRotator; ``_mask`` keeps the actual key values out of logs.
        self._clients = KeyRotator(
            [
                (OpenAI(base_url=config.base_url, api_key=key, timeout=config.request_timeout_s), _mask(key))
                for key in keys
            ]
        )
        logger.info(
            "VLM client ready with %d API key(s)%s.",
            len(self._clients),
            " (round-robin)" if len(self._clients) > 1 else "",
        )

    def analyze(self, image_path: Path) -> ImageAnalysis:
        data_url = encode_image_data_url(image_path, self._config.max_image_edge)
        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _USER_PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ]
        content = self._call_with_retries(messages, image_path)
        return _parse_analysis(content)

    def _call_with_retries(self, messages: list, image_path: Path) -> str:
        """Call the VLM, retrying transient failures up to ``max_retries`` times
        with linear backoff. The last exception is re-raised so the worker can
        record the failure (and the slower housekeeping retry can still apply).

        Every attempt -- the first call and every retry -- draws the next key
        from the rotation, not just fresh calls. That matters most exactly when
        it fires: a 429 from one key's retry lands on a *different* key next,
        rather than hammering the same limited one.
        """
        attempts = max(1, self._config.max_retries)
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            client, key_label = self._clients.next()
            try:
                response = client.chat.completions.create(
                    model=self._config.model,
                    messages=messages,
                    max_tokens=self._config.max_tokens,
                    temperature=self._config.temperature,
                    response_format={"type": "json_object"},
                )
                return response.choices[0].message.content or ""
            except Exception as exc:  # noqa: BLE001 - retry any transient failure
                last_exc = exc
                logger.warning(
                    "VLM call failed for %s (key %s, attempt %d/%d): %s",
                    image_path.name, key_label, attempt, attempts, exc,
                )
                if attempt < attempts:
                    time.sleep(self._config.retry_backoff_s * attempt)
        assert last_exc is not None
        raise last_exc


def _mask(key: str) -> str:
    """Last 4 characters only, for logging which key a call/failure used
    without ever writing a usable key fragment to logs."""
    if not key or len(key) < 8:
        return "****"
    return f"...{key[-4:]}"


def _parse_analysis(content: str) -> ImageAnalysis:
    """Parse the model's JSON into an ImageAnalysis, tolerating stray prose or
    code fences by extracting the first ``{...}`` block. A response we cannot
    parse degrades to a non-indexable empty result rather than raising -- an
    unparseable answer is a bad image description, not a pipeline failure."""
    data = _extract_json(content)
    if data is None:
        logger.warning("VLM returned unparseable content; treating as non-indexable.")
        return ImageAnalysis(caption="", text="", indexable=False)

    caption = str(data.get("caption") or "").strip()
    text = str(data.get("text") or "").strip()
    indexable = bool(data.get("indexable", True))
    # A model that flags indexable but returns nothing usable is effectively empty.
    if not caption and not text:
        indexable = False
    return ImageAnalysis(caption=caption, text=text, indexable=indexable)


def _extract_json(content: str) -> dict | None:
    if not content:
        return None
    try:
        return json.loads(content)
    except (json.JSONDecodeError, TypeError):
        pass
    match = re.search(r"\{.*\}", content, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except (json.JSONDecodeError, TypeError):
        return None
