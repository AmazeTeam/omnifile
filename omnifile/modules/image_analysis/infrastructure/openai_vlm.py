"""OpenAI-compatible vision-language client.

One VLM call per image returns a caption, a verbatim text transcription, and an
``indexable`` judgement, as JSON. Mirrors generation/infrastructure/
openai_compatible.py (same ``openai`` SDK, same base_url swap between Groq and a
local server) but sends the vision "list of parts" message content and asks for
a structured JSON object back.

Multiple API keys: a benchmark run makes many more VLM calls than a single Groq
key's rate limit allows, so this client round-robins every call (including
retries) across every key in ``ImageAnalysisConfig.api_keys`` via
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

from omnifile.config.groq_keys import resolve_or_placeholder
from omnifile.modules.image_analysis.contracts.vision_client import IVisionClient
from omnifile.modules.image_analysis.infrastructure.image_encoding import (
    encode_image_data_url,
)
from omnifile.modules.shared.key_rotation import KeyRotator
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
        keys = resolve_or_placeholder(config.api_keys)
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
        """Call the VLM, retrying transient failures up to ``max_retries`` times.
        The last exception is re-raised so the worker can record the failure
        (and the slower housekeeping retry can still apply).

        Every attempt -- the first call and every retry -- draws the next key
        from the rotation, not just fresh calls. That matters most exactly when
        it fires: a 429 from one key's retry lands on a *different* key next,
        rather than hammering the same limited one.

        Backoff is failure-specific rather than one flat linear delay, because
        a flat few-second wait is the wrong answer for either failure mode it
        was hitting in practice:
          - Rate limits (Groq TPM): a 2-4s wait almost never survives a
            per-minute token-budget window. Honor the API's own ``Retry-After``
            header when present; otherwise back off exponentially, capped, long
            enough to plausibly clear the window.
          - Truncated/invalid structured output ("json_validate_failed", "max
            completion tokens reached before generating a valid document"):
            the model ran out of room mid-JSON. Retrying with the *same*
            ``max_tokens`` reproduces the identical failure -- it isn't
            transient, it's under-budgeted. Escalate the token budget for the
            retry instead of just waiting.
        """
        attempts = max(1, self._config.max_retries)
        max_tokens = self._config.max_tokens
        last_exc: Exception | None = None
        for attempt in range(1, attempts + 1):
            client, key_label = self._clients.next()
            try:
                response = client.chat.completions.create(
                    model=self._config.model,
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=self._config.temperature,
                    response_format={"type": "json_object"},
                )
                return response.choices[0].message.content or ""
            except Exception as exc:  # noqa: BLE001 - retry any transient failure
                last_exc = exc
                kind = _classify(exc)
                logger.warning(
                    "VLM call failed for %s (key %s, attempt %d/%d, %s): %s",
                    image_path.name, key_label, attempt, attempts, kind, exc,
                )
                if attempt >= attempts:
                    break
                if kind == "refused":
                    # Not transient and not a budget problem -- see
                    # _classify's docstring. Retrying (even on a different
                    # key) reruns the identical model/prompt/image and will
                    # refuse again; fail now instead of burning the rest of
                    # the retry budget on a foregone conclusion.
                    logger.warning(
                        "VLM returned no content for %s; not retrying inline.",
                        image_path.name,
                    )
                    break
                if kind == "rate_limit":
                    delay = _rate_limit_delay(exc, attempt, self._config.retry_backoff_s)
                    if delay is None:
                        # Budget exhaustion, not a blip -- don't hold a worker
                        # thread for it. Housekeeping retries this job later.
                        logger.warning(
                            "VLM rate limit for %s needs a longer wait than an inline "
                            "retry should hold a worker for; failing to the job-level "
                            "retry instead.", image_path.name,
                        )
                        break
                    time.sleep(delay)
                elif kind == "truncated":
                    # Give the next attempt more room; capped well under a
                    # runaway budget (also bounds cost/latency of one image).
                    max_tokens = min(max_tokens * 2, 8192)
                    time.sleep(self._config.retry_backoff_s)
                else:
                    time.sleep(self._config.retry_backoff_s * attempt)
        assert last_exc is not None
        if _classify(last_exc) == "refused":
            raise VLMRefusedError(_refusal_message(image_path)) from last_exc
        raise last_exc


class VLMRefusedError(RuntimeError):
    """The vision model returned no content at all for an image -- see
    ``_classify``'s docstring for why this is distinguished from a genuine
    truncation. Raised (chaining the original provider exception) instead of
    letting the raw SDK error propagate, so what ends up recorded on the job
    and shown to the user is a sentence explaining what happened, not an
    unparsed provider error blob."""


def _refusal_message(image_path: Path) -> str:
    return (
        f'The vision model declined to describe "{image_path.name}" -- it returned '
        "no content at all, with no error detail explaining why. This is "
        "consistent with a hosted provider's safety/content filter silently "
        "refusing sensitive-looking images (ID documents, faces, and similar are "
        "common triggers), not a transient failure, so retrying will not help. "
        "Try a different image analysis provider in Settings, or exclude this "
        "file from indexing."
    )


_TRUNCATION_MARKERS = (
    "max completion tokens",
    "max_tokens",
    "length_finish_reason",
)


def _classify(exc: Exception) -> str:
    """Sort a VLM-call failure into "rate_limit" / "refused" / "truncated" /
    "other" so the retry loop can react appropriately instead of treating
    every failure identically. String-matched (not just isinstance) because
    Groq's OpenAI-compatible endpoint reports some of these as plain 400s
    with a distinctive message rather than a dedicated SDK exception type.

    "json_validate_failed" (Groq's own JSON-mode validator rejecting the
    model's output) covers two genuinely different failures that happen to
    share one error code, and only one of them is fixable by retrying with
    more room:
      - non-empty ``failed_generation``: the model wrote PARTIAL json and ran
        out of tokens mid-object -- escalating max_tokens genuinely helps
        (the "truncated" path below).
      - empty ``failed_generation``: the model wrote NOTHING. A bigger token
        budget cannot produce tokens the model never started writing -- this
        looks like a hosted provider's safety/content-moderation stop before
        any generation began. Observed live on a government-ID photo (see
        docs/CHANGELOG.md, "VLM refusal on sensitive images...").
    Telling them apart needs the parsed error body (``exc.body`` on a real
    ``openai.BadRequestError``), which a plain string doesn't carry -- when
    that's unavailable (including a plain ``RuntimeError``, as this module's
    own tests use to exercise the string-matching path), this falls back to
    "truncated", the older behaviour, rather than guessing "refused" from
    text alone.
    """
    import openai

    if isinstance(exc, openai.RateLimitError):
        return "rate_limit"
    message = str(exc).lower()
    if "rate limit" in message or "rate_limit" in message or "429" in message:
        return "rate_limit"
    if getattr(exc, "code", None) == "json_validate_failed" or "json_validate_failed" in message:
        body = getattr(exc, "body", None)
        if isinstance(body, dict) and "failed_generation" in body and not body["failed_generation"]:
            return "refused"
        return "truncated"
    if any(marker in message for marker in _TRUNCATION_MARKERS):
        return "truncated"
    return "other"


# Longest an inline retry will ever block a worker thread. Past this, waiting
# is the wrong layer: the thread is one of a small fixed pool
# (WorkerConfig.image_analysis_workers), so sleeping it out stalls every other
# image behind it. A wait this long means a real budget exhaustion (e.g. Groq's
# tokens-per-DAY limit, observed live: "try again in 33m17s"), not a momentary
# blip -- fail the image instead and let the job-level housekeeping retry
# (error_policies.ERR_IMAGE_ANALYSIS_FAILED) pick it up later, which is exactly
# the layer designed for slow recovery.
_MAX_INLINE_RETRY_WAIT_S = 60.0


def _rate_limit_delay(exc: Exception, attempt: int, base_backoff_s: float) -> float | None:
    """Seconds to wait before the next inline attempt, or ``None`` when the
    wait would be too long to hold a worker thread for (see
    ``_MAX_INLINE_RETRY_WAIT_S``) -- the caller then gives up immediately
    rather than sleeping.

    Honors the API's own ``Retry-After`` when present: it knows the real
    window remaining, which a guess never will. Without it, backs off
    exponentially rather than linearly, since a flat few-second wait rarely
    outlasts a per-minute token budget."""
    response = getattr(exc, "response", None)
    if response is not None:
        header = response.headers.get("retry-after") if hasattr(response, "headers") else None
        if header:
            try:
                wait = float(header)
            except ValueError:
                wait = None
            if wait is not None:
                if wait > _MAX_INLINE_RETRY_WAIT_S:
                    return None
                return max(base_backoff_s, wait)
    return min(_MAX_INLINE_RETRY_WAIT_S, base_backoff_s * (2 ** attempt))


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
