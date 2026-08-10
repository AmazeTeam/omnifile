"""Image-analysis (VLM) runtime configuration.

A single vision-language model analyses every image: one OpenAI-compatible
vision call returns a caption, a verbatim text transcription, and an
``indexable`` flag. Like GenerationConfig, this is provider-agnostic -- Groq
(hosted, for the POC) and a locally-served open model (production, on the
customer's own hardware) both speak the OpenAI chat-completions API, so
switching is a change of ``base_url`` + ``model`` + keys, not new code.

Multiple API keys: a benchmark run makes far more VLM calls than one Groq key's
rate limit allows, so several keys can be configured and the vision client
round-robins across them (see infrastructure/openai_vlm.py +
modules/shared/key_rotation.py). Same GROQ_API_KEYS source and rotation the
LLM/generation stage uses, see config/groq_keys.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from omnifile.config.groq_keys import load_groq_api_keys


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
    api_keys: list[str] = field(default_factory=load_groq_api_keys)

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
        return cls(base_url=base_url, model=model, api_keys=["ollama"])
