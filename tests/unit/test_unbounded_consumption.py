"""Bounds on what one request, and one indexing run, can cost.

Three unbounded things existed: a request's input size, the number of model
calls in flight at once, and the number of vision-model calls a single indexing
run could schedule. Each is cheap to trigger and paid for in tokens.

The tests assert the bound holds, and -- where it matters most -- that it holds
for the *duration of the work* rather than the duration of the function call.
The streaming case is the one that would otherwise pass while protecting
nothing.
"""
from __future__ import annotations

import asyncio

import pydantic
import pytest
from fastapi import HTTPException

from omnifile.apps.api_shared.concurrency import ConcurrencyLimiter
from omnifile.apps.api_shared.wire import AskRequest, SettingsIn
from omnifile.config.api import (
    MAX_CONTEXT_TOKENS,
    MAX_OUTPUT_TOKENS,
    MAX_QUESTION_CHARS,
    MAX_TOP_K,
)
from omnifile.modules.text_indexing.domain.run_budget import RunBudget

# ── 1. Oversized input is rejected before any model call ──────────────────


@pytest.mark.parametrize(
    "kwargs",
    [
        {"question": "x" * (MAX_QUESTION_CHARS + 1)},
        {"question": ""},
        {"question": "hi", "topK": MAX_TOP_K + 1},
        {"question": "hi", "topK": 0},
        {"question": "hi", "topK": -5},
    ],
)
def test_oversized_ask_is_rejected_by_validation(kwargs):
    """Rejected at the model boundary, so FastAPI answers 422 before the route
    body runs -- no retrieval, no prompt built, no tokens spent.

    chatId is supplied on every case (it became required when chat history
    landed): without it the request would fail validation for a missing field
    instead, and this test would keep passing even if the bounds were deleted.
    """
    with pytest.raises(pydantic.ValidationError):
        AskRequest(chatId="chat-1", **kwargs)


def test_a_realistic_question_still_fits():
    """The bound must not break normal use -- a long paragraph is fine."""
    AskRequest(
        question="Summarise the vendor contract. " * 100, topK=10, chatId="chat-1"
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"maxTokens": MAX_OUTPUT_TOKENS + 1},
        {"maxTokens": 1_000_000},
        {"maxTokens": 0},
        {"contextTokens": MAX_CONTEXT_TOKENS + 1},
        {"contextTokens": 1},
        {"defaultTopK": MAX_TOP_K + 1},
        {"temperature": 99.0},
        {"temperature": -1.0},
    ],
)
def test_extreme_settings_are_rejected(kwargs):
    """Settings are a cost dial: maxTokens=1_000_000 made every later answer as
    expensive as a thousand normal ones, and nothing stopped it."""
    with pytest.raises(pydantic.ValidationError):
        SettingsIn(**kwargs)


def test_reasonable_settings_still_accepted():
    SettingsIn(maxTokens=2048, contextTokens=6000, defaultTopK=10, temperature=0.2)


# ── 2. Concurrent inference is bounded ────────────────────────────────────


def test_flood_of_requests_cannot_exceed_the_limit():
    limiter = ConcurrencyLimiter(2, "inference")
    limiter.acquire()
    limiter.acquire()

    with pytest.raises(HTTPException) as excinfo:
        limiter.acquire()
    assert excinfo.value.status_code == 429
    assert excinfo.value.headers["Retry-After"]

    # A finished request frees exactly one slot -- not all of them.
    limiter.release()
    limiter.acquire()
    with pytest.raises(HTTPException):
        limiter.acquire()


def test_slot_is_released_even_when_the_handler_raises():
    """A leaked slot is permanent and would throttle the app to zero, so the
    failure path matters more than the success path."""
    limiter = ConcurrencyLimiter(1, "inference")
    with pytest.raises(ValueError):
        with limiter.slot():
            raise ValueError("handler blew up")
    with limiter.slot():
        pass  # would raise 429 if the slot had leaked


def test_over_release_is_loud():
    """BoundedSemaphore turns a mismatched acquire/release into an error rather
    than silently inflating the limit."""
    limiter = ConcurrencyLimiter(1, "inference")
    with pytest.raises(ValueError):
        limiter.release()


# ── The streaming case: the slot must outlive the response object ─────────


def _drain(agen) -> list:
    async def run():
        return [chunk async for chunk in agen]

    return asyncio.run(run())


def test_streaming_ask_holds_its_slot_for_the_whole_generation():
    """The bug this prevents: releasing when StreamingResponse is constructed.

    The response object is built in microseconds while the generation it
    represents runs for seconds, so a limiter released at construction would
    cap nothing at all. Here the slot is asserted still held *mid-stream*.
    """
    limiter = ConcurrencyLimiter(1, "inference")
    limiter.acquire()

    observed: list[bool] = []

    async def generation():
        for _ in range(3):
            # Still generating: a second request must be refused right now.
            try:
                limiter.acquire()
                observed.append(False)  # slot was free -> not held
                limiter.release()
            except HTTPException:
                observed.append(True)  # correctly still held
            yield "data: chunk\n\n"

    _drain(limiter.hold_until_stream_ends(generation()))

    assert observed == [True, True, True]
    # ...and released once the stream finished.
    limiter.acquire()


def test_streaming_slot_is_released_when_the_stream_errors():
    limiter = ConcurrencyLimiter(1, "inference")
    limiter.acquire()

    async def failing():
        yield "data: partial\n\n"
        raise RuntimeError("provider died")

    with pytest.raises(RuntimeError):
        _drain(limiter.hold_until_stream_ends(failing()))

    limiter.acquire()  # 429 here would mean the slot leaked


def test_streaming_slot_is_released_when_the_client_disconnects():
    """A cancelled generator is the normal case in a desktop app -- users stop
    answers routinely -- and a slot leaked here would be permanent."""
    limiter = ConcurrencyLimiter(1, "inference")
    limiter.acquire()

    async def endless():
        while True:
            yield "data: chunk\n\n"

    async def run():
        wrapped = limiter.hold_until_stream_ends(endless())
        await wrapped.__anext__()
        await wrapped.aclose()  # what Starlette does on disconnect

    asyncio.run(run())
    limiter.acquire()


def test_organization_and_ask_are_limited_independently():
    """A long organization analysis must not consume Ask's capacity."""
    from omnifile.apps.api_shared.concurrency import ASK_LIMITER, ORGANIZE_LIMITER

    assert ASK_LIMITER is not ORGANIZE_LIMITER
    assert ORGANIZE_LIMITER.limit >= 1


# ── 3. One indexing run's VLM work is bounded ─────────────────────────────


def test_run_budget_caps_total_operations():
    budget = RunBudget(10)
    assert budget.take(4) == 4
    assert budget.take(4) == 4
    # Only 2 left, so an 8-image document gets a partial grant, not 8.
    assert budget.take(8) == 2
    assert budget.take(1) == 0
    assert budget.exhausted


def test_run_budget_grants_partially_rather_than_refusing():
    """A document straddling the limit still gets some images analysed; the
    remainder is reported instead of silently dropped."""
    budget = RunBudget(5)
    assert budget.take(100) == 5
    assert budget.used == 5


def test_run_budget_resets_per_run():
    """Without the reset a long-lived process would exhaust the budget once and
    never analyse another image."""
    budget = RunBudget(3)
    budget.take(3)
    assert budget.exhausted
    budget.reset()
    assert not budget.exhausted
    assert budget.take(3) == 3


def test_run_budget_is_thread_safe():
    """Extraction runs on several worker threads; without the lock two could
    read the same count and both admit the call that crosses the limit."""
    import threading

    budget = RunBudget(100)
    granted: list[int] = []
    lock = threading.Lock()

    def worker():
        total = sum(budget.take(1) for _ in range(50))
        with lock:
            granted.append(total)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sum(granted) == 100  # never more than the limit, across 400 attempts


def test_oversized_image_workload_cannot_exceed_the_run_budget():
    """The concrete scenario: documents carrying far more images than the run
    allows. Extraction claims per document, so the total is capped even though
    no single document is."""
    budget = RunBudget(500)
    documents = [900, 900, 900, 900]  # 3600 images offered
    analysed = sum(budget.take(n) for n in documents)
    assert analysed == 500
    assert budget.take(1) == 0
