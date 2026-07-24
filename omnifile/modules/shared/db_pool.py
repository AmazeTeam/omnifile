"""Shared, process-wide connection pools for the Postgres-backed adapters.

Every store (JobsBuffer, MetadataBuffer, ChunksBuffer, VectorBuffer,
PostgresMetadataDB, PostgresChunkStore, PgVectorStore) used to open a brand
new connection per method call. That's correct but expensive: a TCP
handshake plus Postgres auth typically costs single-digit-to-tens of
milliseconds, and a single indexed document triggers ~15-20 of these calls
across discovery, the three stage workers, and storage. Across a real corpus
that overhead dwarfs the actual work being done.

One pool per distinct database URL, shared by every adapter pointed at that
URL (they're always the same URL in this single-database architecture -- see
shared/postgres_init.py + shared/buffers_init.py), removes that cost once the
pool has warmed up: `pool.connection()` borrows an already-open connection
instead of dialing a new one.
"""
from __future__ import annotations

import threading

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pools: dict[str, ConnectionPool] = {}
_lock = threading.Lock()


def get_pool(database_url: str, min_size: int = 2, max_size: int = 10) -> ConnectionPool:
    """Return the shared pool for ``database_url``, creating it on first use.

    Cached process-wide (double-checked locking), not per adapter instance:
    every class constructed against the same URL shares one small set of
    physical connections rather than each maintaining its own pool (which
    would multiply the connection count by the number of adapter classes for
    no benefit -- they never use a connection at the same instant per call).
    """
    pool = _pools.get(database_url)
    if pool is not None:
        return pool
    with _lock:
        pool = _pools.get(database_url)
        if pool is None:
            pool = ConnectionPool(
                database_url,
                min_size=min_size,
                max_size=max_size,
                kwargs={"row_factory": dict_row},
                open=True,
            )
            _pools[database_url] = pool
        return pool
