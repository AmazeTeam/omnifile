"""Image-analysis (VLM) runtime configuration.

A single vision-language model analyses every image: one OpenAI-compatible
vision call returns a caption, a verbatim text transcription, and an
``indexable`` flag. Like GenerationConfig, this is provider-agnostic -- Groq
(hosted, for the POC) and a locally-served open model (production, on the
customer's own hardware) both speak the OpenAI chat-completions API, so
switching is a change of ``base_url`` + ``model`` + key, not new code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass
class ImageAnalysisConfig:
    """Tunables for the VLM image-analysis stage."""

    # OpenAI-compatible vision endpoint. Groq: https://api.groq.com/openai/v1
    base_url: str = "https://api.groq.com/openai/v1"

    # The VLM model id. OmniFile targets open-source VLMs so a customer can run
    # it locally on their own hardware; the POC borrows Groq's hosting. Verified
    # available on Groq; change to whatever open VLM the deployment serves.
    model: str = "qwen/qwen3.6-27b"

    # No key in source. Groq reads GROQ_API_KEY; a locally-served model needs no
    # real key but the OpenAI client requires a non-empty string.
    api_key: str | None = field(default_factory=lambda: os.environ.get("GROQ_API_KEY"))

    # Low temperature: transcription/description should be faithful, not creative.
    temperature: float = 0.1
    max_tokens: int = 1024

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
