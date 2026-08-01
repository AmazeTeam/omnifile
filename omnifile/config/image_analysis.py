"""Image-analysis (VLM) runtime configuration.

A single vision-language model analyses every image: one OpenAI-compatible
vision call returns a caption, a verbatim text transcription, and an
``indexable`` flag. Like GenerationConfig, this is provider-agnostic -- Groq
(hosted, for the POC) and a locally-served open model (production, on the
customer's own hardware) both speak the OpenAI chat-completions API, so
switching is a change of ``base_url`` + ``model`` + key, not new code.

Multiple API keys: a benchmark run makes far more VLM calls than one Groq key's
rate limit allows, so several keys can be configured and the vision client
round-robins across them (see infrastructure/openai_vlm.py + key_rotation.py).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _load_api_keys_from_env() -> list[str]:
    """``GROQ_API_KEYS`` is a comma-separated list, e.g.
    ``GROQ_API_KEYS=gsk_aaa,gsk_bbb,gsk_ccc``. Empty entries (stray commas /
    whitespace) are dropped. Absent or empty -> no keys from this source, and
    ``ImageAnalysisConfig.resolved_api_keys()`` falls back to the single
    ``api_key`` field below."""
    raw = os.environ.get("GROQ_API_KEYS", "")
    return [key.strip() for key in raw.split(",") if key.strip()]


@dataclass
class ImageAnalysisConfig:
    """Tunables for the VLM image-analysis stage."""

    # OpenAI-compatible vision endpoint. Groq: https://api.groq.com/openai/v1
    base_url: str = "https://api.groq.com/openai/v1"

    # The VLM model id. OmniFile targets open-source VLMs so a customer can run
    # it locally on their own hardware; the POC borrows Groq's hosting. Verified
    # available on Groq; change to whatever open VLM the deployment serves.
    model: str = "qwen/qwen3.6-27b"

    # Multiple keys for round-robin (see module docstring). Read from
    # GROQ_API_KEYS (comma-separated) by default; pass explicitly to override
    # (e.g. tests, or a caller that already has keys from elsewhere).
    api_keys: list[str] = field(default_factory=_load_api_keys_from_env)

    # Single-key fallback, kept for backward compatibility (also what
    # ``for_ollama`` uses -- a local server needs no rotation). No key in
    # source: Groq reads GROQ_API_KEY; a locally-served model needs no real key
    # but the OpenAI client requires a non-empty string.
    api_key: str | None = field(default_factory=lambda: os.environ.get("GROQ_API_KEY"))

    def resolved_api_keys(self) -> list[str]:
        """The key(s) the vision client should rotate across.

        Precedence: explicit/``GROQ_API_KEYS`` list, then the single
        ``api_key``, then a placeholder (matches the old single-key behaviour
        for a misconfigured/local setup where the client still needs to
        construct without raising).
        """
        if self.api_keys:
            return list(self.api_keys)
        if self.api_key:
            return [self.api_key]
        return ["missing"]

    # Low temperature: transcription/description should be faithful, not creative.
    temperature: float = 0.1
    # A dense screenshot/table/document page can need well over 1024 tokens
    # of verbatim transcription; too tight a budget was a real, observed
    # failure mode (structured JSON output truncated before it finished,
    # surfacing as "json_validate_failed" / "max completion tokens reached
    # before generating a valid document"). openai_vlm.py's retry loop also
    # escalates this per-call on a truncation failure, up to 8192.
    max_tokens: int = 2048

    # Per-call wall-clock budget (seconds) for one VLM request.
    request_timeout_s: float = 60.0

    # Inline retry of a failed VLM call before the image is recorded as failed
    # (transient network / rate-limit errors). This is the fast, per-call retry;
    # the housekeeping/error-policy layer is the slower backstop for whole jobs.
    max_retries: int = 3
    retry_backoff_s: float = 2.0

    # Large images are downscaled so their longest edge is at most this many
    # pixels before being sent (bounds request size / cost; VLMs gain nothing
    # from full-resolution photographs for captioning + OCR). 0 disables it.
    max_image_edge: int = 1536

    # Where images pulled out of documents are written for the VLM to read.
    # Housekeeping removes a job's directory once the job is done.
    scratch_dir: str = "data/images"

    @classmethod
    def for_ollama(
        cls,
        model: str = "qwen2.5vl",
        base_url: str = "http://localhost:11434/v1",
    ) -> "ImageAnalysisConfig":
        """Local preset: a running Ollama server, no real API key required."""
        return cls(base_url=base_url, model=model, api_key="ollama")
