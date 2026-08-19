"""Explicit failure policy for the classification call.

Before this module the pipeline had no failure policy at all: a batch that hit
a rate limit, an oversized-request rejection, or a truncated reply was dropped
with a warning, and its files were silently left unorganized. The only retry in
the system came from the OpenAI SDK's own default (``max_retries=2``), which is
invisible to the application, is not configured by OmniFile, and does not apply
to HTTP 413 at all.

Key rotation is not a retry mechanism either. ``KeyRotator`` spreads load
round-robin across keys; it does not re-issue a failed request, and treating it
as recovery is how the absence of one went unnoticed.

The policy here is deliberately small and explicit:

    rate limited / transient   -> wait, retry the SAME batch
    request too large          -> SPLIT the batch, retry both halves
    reply truncated            -> SPLIT the batch (shorter reply per request)
    malformed / unparseable    -> retry once, then give up on this batch
    retries exhausted          -> report the batch as failed, with its files

Every path ends in a recorded outcome. Nothing returns silently.
"""
from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Callable, Sequence, TypeVar

from omnifile.config.agent import ProviderLimits

logger = logging.getLogger(__name__)

T = TypeVar("T")


class Outcome:
    """How one attempt at one batch ended."""

    OK = "ok"
    RATE_LIMITED = "rate_limited"
    TOO_LARGE = "too_large"
    TRUNCATED = "truncated"
    MALFORMED = "malformed"
    ERROR = "error"


@dataclass
class CallMetrics:
    """Aggregate observability for one organization run.

    Counts only. No document content, no filenames, no keys -- this is intended
    to be safe to log and to persist, which it would not be if it carried any
    of the text that was classified.
    """

    calls: int = 0
    retries: int = 0
    splits: int = 0
    rate_limited: int = 0
    too_large: int = 0
    truncated: int = 0
    malformed: int = 0
    failed_batches: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_seconds: float = 0.0

    def as_dict(self) -> dict:
        return {
            "llmCalls": self.calls,
            "retries": self.retries,
            "batchSplits": self.splits,
            "rateLimited": self.rate_limited,
            "requestsTooLarge": self.too_large,
            "truncatedReplies": self.truncated,
            "malformedReplies": self.malformed,
            "failedBatches": self.failed_batches,
            "promptTokens": self.prompt_tokens,
            "completionTokens": self.completion_tokens,
            "llmSeconds": round(self.llm_seconds, 2),
        }


def classify_error(exc: BaseException) -> str:
    """Map a provider exception onto an outcome, without importing the SDK.

    Matching on status code and message text rather than on exception classes
    keeps this working across providers (and across SDK versions) instead of
    coupling the policy to ``openai``'s exception hierarchy. A misclassification
    is safe: anything unrecognised is treated as a transient error and retried
    a bounded number of times.
    """
    status = getattr(exc, "status_code", None) or getattr(exc, "http_status", None)
    text = f"{type(exc).__name__}: {exc}".lower()

    if status == 413 or "too large" in text or "reduce your message size" in text:
        return Outcome.TOO_LARGE
    if status == 429 or "rate limit" in text or "rate_limit" in text or "quota" in text:
        return Outcome.RATE_LIMITED
    if status in (408, 500, 502, 503, 504):
        return Outcome.ERROR
    if "timeout" in text or "timed out" in text or "connection" in text:
        return Outcome.ERROR
    return Outcome.ERROR


def retry_after_seconds(exc: BaseException, attempt: int, limits: ProviderLimits) -> float:
    """How long to wait before retrying.

    Honours a provider-supplied ``Retry-After`` when one is present, since the
    provider knows better than any backoff curve. Otherwise exponential with
    jitter -- the jitter matters because several batches failing at once would
    otherwise all retry at the same instant and re-trigger the same limit.
    """
    header = None
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            header = response.headers.get("retry-after")
        except Exception:  # noqa: BLE001 - header access is best-effort
            header = None
    if header:
        try:
            return min(float(header), limits.backoff_max_seconds)
        except (TypeError, ValueError):
            pass
    delay = limits.backoff_base_seconds * (2 ** attempt)
    return min(delay, limits.backoff_max_seconds) * (0.75 + random.random() * 0.5)


class RateLimiter:
    """Simple rolling-window pacing, so batches are not issued flat out.

    The measured failure this prevents: batches were issued back to back, so a
    corpus needing four requests spent its whole per-minute token allowance in
    a few seconds and the later requests were rejected. Disabled entirely when
    ``tokens_per_minute`` is None, which is the right setting for a local model.
    """

    def __init__(self, limits: ProviderLimits, sleep: Callable[[float], None] = time.sleep):
        self._limits = limits
        self._sleep = sleep
        self._events: list[tuple[float, int]] = []

    def acquire(self, estimated_tokens: int) -> float:
        tpm = self._limits.tokens_per_minute
        rpm = self._limits.requests_per_minute
        if not tpm and not rpm:
            return 0.0
        waited = 0.0
        while True:
            now = time.monotonic()
            self._events = [(t, n) for t, n in self._events if now - t < 60.0]
            spent = sum(n for _, n in self._events)
            over_tokens = bool(tpm) and spent + estimated_tokens > tpm
            over_requests = bool(rpm) and len(self._events) + 1 > rpm
            if not over_tokens and not over_requests:
                self._events.append((now, estimated_tokens))
                return waited
            oldest = min(t for t, _ in self._events)
            delay = max(0.05, 60.0 - (now - oldest))
            logger.info(
                "Organization pacing: waiting %.1fs to stay inside the provider's "
                "per-minute allowance.", delay,
            )
            self._sleep(delay)
            waited += delay


@dataclass
class BatchResult:
    """Terminal state of one batch. Every batch produces exactly one of these."""

    items: list
    parsed: object | None
    outcome: str
    attempts: int
    error: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.outcome == Outcome.OK


def run_batch(
    items: Sequence[T],
    *,
    send: Callable[[Sequence[T]], tuple[object | None, str]],
    limits: ProviderLimits,
    metrics: CallMetrics,
    limiter: "RateLimiter | None" = None,
    estimate: Callable[[Sequence[T]], int] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    depth: int = 0,
) -> list[BatchResult]:
    """Send one batch, retrying and splitting as the outcome dictates.

    ``send`` returns ``(parsed_or_None, outcome)`` and may raise. Splitting
    recurses, so one oversized batch becomes as many legal requests as it takes
    -- and every file in it is still accounted for in the returned results.
    """
    if not items:
        return []

    attempt = 0
    last_error: str | None = None
    while attempt <= limits.max_retries:
        if limiter is not None and estimate is not None:
            limiter.acquire(estimate(items))
        started = time.monotonic()
        try:
            metrics.calls += 1
            parsed, outcome = send(items)
        except BaseException as exc:  # noqa: BLE001 - classified, then handled
            metrics.llm_seconds += time.monotonic() - started
            kind = classify_error(exc)
            last_error = f"{type(exc).__name__}: {exc}"
            if kind == Outcome.TOO_LARGE:
                metrics.too_large += 1
                return _split_and_retry(
                    items, send=send, limits=limits, metrics=metrics, limiter=limiter,
                    estimate=estimate, sleep=sleep, depth=depth,
                    reason="the provider rejected the request as too large",
                    error=last_error,
                )
            if kind == Outcome.RATE_LIMITED:
                metrics.rate_limited += 1
            if attempt >= limits.max_retries:
                metrics.failed_batches += 1
                return [BatchResult(list(items), None, kind, attempt + 1, last_error)]
            delay = retry_after_seconds(exc, attempt, limits)
            logger.warning(
                "Organization classification %s (attempt %d/%d); retrying in %.1fs.",
                kind, attempt + 1, limits.max_retries + 1, delay,
            )
            metrics.retries += 1
            sleep(delay)
            attempt += 1
            continue

        metrics.llm_seconds += time.monotonic() - started

        if outcome == Outcome.OK:
            return [BatchResult(list(items), parsed, Outcome.OK, attempt + 1)]

        if outcome == Outcome.TRUNCATED:
            # A shorter reply is the actual fix, and a shorter reply comes from
            # fewer files -- not from waiting and asking the same question again.
            metrics.truncated += 1
            return _split_and_retry(
                items, send=send, limits=limits, metrics=metrics, limiter=limiter,
                estimate=estimate, sleep=sleep, depth=depth,
                reason="the model's reply was cut off by its output limit",
                error=last_error,
            )

        # Malformed: worth exactly one more attempt, since sampling alone can
        # produce a bad parse. Beyond that it is not going to fix itself.
        metrics.malformed += 1
        if attempt >= min(1, limits.max_retries):
            metrics.failed_batches += 1
            return [BatchResult(list(items), None, Outcome.MALFORMED, attempt + 1,
                                "model reply could not be parsed")]
        metrics.retries += 1
        attempt += 1

    metrics.failed_batches += 1
    return [BatchResult(list(items), None, Outcome.ERROR, attempt, last_error)]


def _split_and_retry(
    items: Sequence[T], *, send, limits, metrics, limiter, estimate, sleep, depth, reason, error,
) -> list[BatchResult]:
    """Halve the batch and process both halves independently."""
    from omnifile.modules.agentic.application.batching import split_batch

    if len(items) <= 1 or depth >= 6:
        # Cannot get smaller, or the split has recursed further than any real
        # workload should. Terminal -- but terminal WITH the items attached, so
        # the caller still accounts for every file.
        metrics.failed_batches += 1
        return [BatchResult(list(items), None, Outcome.TOO_LARGE, 1,
                            error or f"{reason}, and the batch cannot be split further")]

    metrics.splits += 1
    logger.info("Organization: splitting a %d-file batch because %s.", len(items), reason)
    results: list[BatchResult] = []
    for half in split_batch(items):
        results.extend(run_batch(
            half, send=send, limits=limits, metrics=metrics, limiter=limiter,
            estimate=estimate, sleep=sleep, depth=depth + 1,
        ))
    return results
