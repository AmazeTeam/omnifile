"""Content hashing and path normalization for change/identity detection.

These two are deliberately separate concerns that used to be conflated: a
file's *identity* (job_id) was previously derived from this module's hash,
which meant an edit minted a new job_id and orphaned the old index entry
(see docs/CHANGELOG.md). job_id is now an opaque surrogate key assigned once
(discovery_producer.py) and never recomputed -- everything in this module
exists purely to answer "have I seen this path before" and "did its content
actually change", never "what is this file's identity".
"""
import hashlib
import os
from pathlib import Path

# Streamed in fixed-size blocks rather than a single f.read(): this hashes the
# FULL file now (see below), and reading a large PDF whole into memory for a
# routine change-detection scan is real, avoidable memory pressure.
_CHUNK_SIZE = 1 << 20  # 1 MiB


def compute_file_hash(file_path: Path) -> str:
    """Content hash of ``file_path``, for change detection only -- never
    identity (see module docstring).

    Full file content, not a prefix: an earlier version hashed only the first
    8KB plus size and mtime, which could MISS a real edit whose bytes fall
    after that prefix while size and mtime happen not to move (e.g. an
    in-place overwrite on a tool that preserves timestamps) -- a false
    negative that left stale content silently unindexed. Full-content hashing
    has no such blind spot; the fixed-size read loop keeps memory bounded
    regardless of file size.
    """
    hasher = hashlib.blake2b(digest_size=16)
    with open(file_path, "rb") as f:
        while True:
            block = f.read(_CHUNK_SIZE)
            if not block:
                break
            hasher.update(block)
    return hasher.hexdigest()


def normalize_path(path: Path | str) -> str:
    """Canonical form of ``path`` used ONLY for matching "is this a file I
    already know about" -- never displayed, never stored as *the* path.

    Two real-world cases this exists for:
      - NTFS silently strips trailing dots/spaces from a filename at the API
        level (``report.pdf`` and ``report.pdf.`` are the same file on disk),
        so path lookups must normalize the same way discovery's own path
        strings are already affected by this OS behaviour.
      - Windows and macOS default filesystems are case-insensitive but
        case-preserving: ``Report.pdf`` and ``report.pdf`` are one file, but
        the display path should keep whatever case is actually on disk.
    Lower-cased, so this is safe on case-sensitive filesystems too (Linux):
    it only ever makes two DIFFERENT files collide if they already differed
    solely by case in a path a case-sensitive filesystem would keep apart --
    an intentionally-named pair, not a real-world accident, and out of scope
    for this project's identity model (see CLAUDE.md on scope).
    """
    text = str(path).rstrip(". ")
    return text.lower()


def normalize_folder_prefix(path: Path | str) -> str:
    """A folder path in the same shape discovery stored its files' paths
    under -- for matching every file under a folder via ``starts_with``
    against the ``path_normalized`` column ``normalize_path`` populates.

    ``resolve()`` first, so ``"C:/Docs"`` and ``"C:\\Docs"`` agree on the
    separator. The trailing separator is added last and matters on its own:
    without it, the folder ".../Reports" would also count every file under a
    sibling ".../Reports-2024".
    """
    resolved = normalize_path(Path(path).resolve())
    return resolved if resolved.endswith(os.sep.lower()) else resolved + os.sep
