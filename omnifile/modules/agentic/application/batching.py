"""Token-aware batching and request-size estimation.

A fixed file count is the wrong unit. File entries differ by an order of
magnitude once summaries and content excerpts are included, so "60 files" can
be a 2,000-token request or a 12,000-token one. The measured consequence was a
60-file batch estimated at ~10,259 tokens against an 8,000-token ceiling, which
the provider rejected outright -- and the pipeline then dropped those files.

This module sizes batches by their estimated cost instead, and provides the
splitting primitive the retry policy uses when a request is rejected as too
large anyway.

Pure functions over plain data: no I/O, no provider calls, so the sizing rules
are testable without a network.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence, TypeVar

from omnifile.config.agent import ProviderLimits

T = TypeVar("T")


def estimate_tokens(text: str, limits: ProviderLimits) -> int:
    """Rough token count for ``text``.

    A character-ratio heuristic on purpose. A real tokenizer would be exact for
    OpenAI models and wrong for everything else this ships against (Groq-hosted
    Llama/Qwen/GPT-OSS, local Ollama), and would add a dependency plus a model
    download to save an occasional extra split. The ratio is chosen to
    OVER-estimate token count slightly, so the error direction is "split one
    batch too early" rather than "send one request too large".
    """
    if not text:
        return 0
    return int(len(text) / max(limits.chars_per_token, 1.0)) + 1


def estimate_entry_tokens(entry: dict, limits: ProviderLimits) -> int:
    """Cost of one file's listing entry, as it will actually be serialised."""
    return estimate_tokens(json.dumps(entry, ensure_ascii=False), limits)


@dataclass(frozen=True)
class RequestBudget:
    """How much room one request has for file entries.

    ``per_batch_input`` is what the caller fills with file entries; everything
    else in the request (system prompt, goal, vocabulary, reserved output) has
    already been subtracted.
    """

    per_batch_input: int
    reserved_output: int
    overhead: int

    @property
    def usable(self) -> int:
        return max(self.per_batch_input, 0)


def compute_budget(limits: ProviderLimits, overhead_tokens: int) -> RequestBudget:
    """Room for file entries in one request, after fixed costs and margin.

    The safety margin is applied to the ceiling rather than to the estimate, so
    a provider that counts tokens slightly differently than the heuristic does
    still leaves the request legal.
    """
    ceiling = int(limits.max_request_tokens * (1.0 - limits.safety_margin))
    room = ceiling - limits.max_output_tokens - overhead_tokens
    return RequestBudget(
        per_batch_input=room,
        reserved_output=limits.max_output_tokens,
        overhead=overhead_tokens,
    )


def plan_batches(
    items: Sequence[T],
    cost: Callable[[T], int],
    budget: RequestBudget,
    *,
    max_items: int,
    min_items: int,
) -> list[list[T]]:
    """Group ``items`` into batches that fit ``budget``.

    Two rules, in order: never exceed ``max_items``, and never exceed the token
    budget. A single item larger than the whole budget still gets its own batch
    rather than being dropped -- the request may fail, but it fails visibly and
    is then handled by the retry policy, which is strictly better than the item
    silently never being classified.

    ``min_items`` bounds how small token pressure can drive a batch, so one
    unusually large file cannot turn the whole run into one request per file.
    """
    if not items:
        return []
    max_items = max(1, max_items)
    min_items = max(1, min(min_items, max_items))

    batches: list[list[T]] = []
    current: list[T] = []
    running = 0
    for item in items:
        item_cost = cost(item)
        would_overflow = running + item_cost > budget.usable
        at_capacity = len(current) >= max_items
        # `current` must be non-empty to close it, otherwise a single oversized
        # item would produce an empty batch and then loop forever.
        if current and (at_capacity or (would_overflow and len(current) >= min_items)):
            batches.append(current)
            current, running = [], 0
        current.append(item)
        running += item_cost
    if current:
        batches.append(current)
    return batches


def split_batch(batch: Sequence[T]) -> list[list[T]]:
    """Halve a batch. Used when the provider rejects a request as too large.

    Halving rather than re-estimating: the estimate has already been shown
    wrong by the rejection, so the only trustworthy information left is that
    this exact payload was too big. A single-item batch cannot be split and is
    returned unchanged, which the caller must treat as terminal for that batch.
    """
    if len(batch) <= 1:
        return [list(batch)]
    middle = len(batch) // 2
    return [list(batch[:middle]), list(batch[middle:])]


def flatten(batches: Iterable[Sequence[T]]) -> list[T]:
    return [item for batch in batches for item in batch]
