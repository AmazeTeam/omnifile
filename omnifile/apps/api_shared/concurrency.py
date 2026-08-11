"""How much inference may be in flight at once.

Bounding one request's size is not enough: nothing stopped a caller issuing a
hundred /ask requests, each within its limits, and having a hundred model calls
running together. Desktop is one user on one machine, so the ceiling is small
and in-memory -- no Redis, no usage ledger, no rate limiting over time. This
caps *simultaneous* work only.

Rejection is immediate rather than queued. A caller that waits behind a full
queue has still committed the work; a 429 lets them decide, and the desktop UI
can say "busy" instead of appearing to hang.

The streaming case is the one that has to be right. A ``StreamingResponse`` is
constructed long before the model has produced anything, so releasing a slot
when the response object is created would let unlimited generations overlap --
each holding a slot for microseconds while the actual inference runs for
seconds. ``hold_until_stream_ends`` therefore keeps the slot until the
generator is exhausted, raises, or the client disconnects.
"""
from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from typing import AsyncIterator, Iterator

from fastapi import HTTPException

from omnifile.config.api import RETRY_AFTER_SECONDS

logger = logging.getLogger(__name__)


class ConcurrencyLimiter:
    """A named, non-blocking cap on concurrent work.

    ``BoundedSemaphore`` rather than a counter: it raises on an over-release,
    which turns a mismatched acquire/release pair into a loud bug instead of a
    slot leak that slowly throttles the app to zero.
    """

    def __init__(self, limit: int, name: str) -> None:
        self._semaphore = threading.BoundedSemaphore(limit)
        self._limit = limit
        self._name = name

    @property
    def limit(self) -> int:
        return self._limit

    def _reject(self) -> HTTPException:
        logger.info("%s at capacity (%d); rejecting request.", self._name, self._limit)
        return HTTPException(
            status_code=429,
            detail=(
                f"OmniFile is already handling {self._limit} concurrent "
                f"{self._name} request(s). Try again in a moment."
            ),
            headers={"Retry-After": str(RETRY_AFTER_SECONDS)},
        )

    def acquire(self) -> None:
        """Take a slot or raise 429. Caller owns releasing it."""
        if not self._semaphore.acquire(blocking=False):
            raise self._reject()

    def release(self) -> None:
        self._semaphore.release()

    @contextmanager
    def slot(self) -> Iterator[None]:
        """For a request that finishes when its handler returns."""
        self.acquire()
        try:
            yield
        finally:
            self.release()

    async def hold_until_stream_ends(
        self, stream: AsyncIterator[str]
    ) -> AsyncIterator[str]:
        """Wrap an SSE generator so the slot outlives the response object.

        The slot must already be held (acquire() before building the
        StreamingResponse) -- taking it here would be too late, because the
        route has already committed to responding by then.

        ``finally`` covers all three endings that matter: normal completion, an
        exception mid-generation, and the client disconnecting (which cancels
        this generator). A slot leaked on disconnect would be permanent, and a
        desktop app cancels streams routinely.
        """
        try:
            async for chunk in stream:
                yield chunk
        finally:
            self.release()


# Desktop's process-wide limiters. Ask and test-connection share one because
# both perform a real model call and are paid for the same way -- a "test" that
# bypassed the cap would be an obvious way around it.
from omnifile.config.api import (  # noqa: E402 - after the class it configures
    MAX_CONCURRENT_ASK,
    MAX_CONCURRENT_ORGANIZE,
)

ASK_LIMITER = ConcurrencyLimiter(MAX_CONCURRENT_ASK, "inference")
ORGANIZE_LIMITER = ConcurrencyLimiter(MAX_CONCURRENT_ORGANIZE, "organization")
