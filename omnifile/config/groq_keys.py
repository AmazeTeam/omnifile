"""Single source of Groq API keys for every Groq-backed consumer.

There used to be two separate env vars -- ``GROQ_API_KEY`` for the LLM
(generation) stage and ``GROQ_API_KEYS`` for the VLM (image-analysis) stage,
with the VLM falling back to the singular var when the plural one was unset.
That split is gone: ``GROQ_API_KEYS`` is now the only env var read for Groq
keys anywhere in the system, and one key works fine as a one-item list.
"""
from __future__ import annotations

import os


def load_groq_api_keys() -> list[str]:
    """``GROQ_API_KEYS`` is a comma-separated list, e.g.
    ``GROQ_API_KEYS=gsk_aaa,gsk_bbb,gsk_ccc``. Empty entries (stray commas /
    whitespace) are dropped. Absent or empty -> no keys."""
    raw = os.environ.get("GROQ_API_KEYS", "")
    return [key.strip() for key in raw.split(",") if key.strip()]


def resolve_or_placeholder(keys: list[str]) -> list[str]:
    """Guard against constructing a KeyRotator with zero keys -- a
    misconfigured setup where the provider is Groq but GROQ_API_KEYS was
    never set. The client still constructs; the resulting 401 from Groq at
    call time is a much clearer failure than a crash at startup."""
    return list(keys) if keys else ["missing"]
