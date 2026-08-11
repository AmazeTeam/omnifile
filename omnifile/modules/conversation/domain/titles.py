"""Pure title derivation for a new chat -- no LLM call, no I/O.

A chat's title is set once, from its first question, and never changes
(matches the ChatGPT/Claude convention users already know). Truncating the
question itself is simple, free, and good enough; an LLM-generated summary
title is a real feature with its own cost/latency, not something this v1
needs."""
from __future__ import annotations


def derive_title(question: str, max_len: int = 60) -> str:
    collapsed = " ".join(question.split())
    if not collapsed:
        return "New chat"
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 1].rstrip() + "…"
