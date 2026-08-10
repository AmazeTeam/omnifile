"""KeyRotator: thread-safe round-robin used to spread Groq calls (LLM
generation and VLM image analysis) across several API keys. Pure logic, no
network -- exercises the rotation guarantee directly."""
from __future__ import annotations

import threading

import pytest

from omnifile.modules.shared.key_rotation import KeyRotator


def test_cycles_in_order():
    rotator = KeyRotator(["a", "b", "c"])
    picks = [rotator.next() for _ in range(7)]
    assert picks == ["a", "b", "c", "a", "b", "c", "a"]


def test_single_item_always_returns_it():
    rotator = KeyRotator(["only"])
    assert [rotator.next() for _ in range(4)] == ["only"] * 4


def test_empty_list_raises():
    with pytest.raises(ValueError):
        KeyRotator([])


def test_len_reports_item_count():
    assert len(KeyRotator(["a", "b", "c", "d"])) == 4


def test_concurrent_calls_are_balanced():
    """Many threads hammering next() concurrently must still split the load
    evenly -- the failure mode this guards against is two threads reading the
    same index before either advances it, over-serving one key."""
    items = ["a", "b", "c", "d"]
    rotator = KeyRotator(items)
    picks: list[str] = []
    lock = threading.Lock()

    def worker(n: int) -> None:
        local = [rotator.next() for _ in range(n)]
        with lock:
            picks.extend(local)

    threads = [threading.Thread(target=worker, args=(50,)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    total = len(items) * 8 * 50 // len(items)  # == 8*50 == 400
    assert len(picks) == 8 * 50
    counts = {item: picks.count(item) for item in items}
    expected = (8 * 50) // len(items)
    # Every item gets exactly its share -- no duplicates or skips from a race.
    assert all(c == expected for c in counts.values()), counts
