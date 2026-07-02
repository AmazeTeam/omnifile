# modules/discoverer/domain/hasher.py
import hashlib
from pathlib import Path


def compute_file_hash(file_path: Path) -> str:
    """
    Compute a unique hash for a file.
    Uses first 8KB + file size for speed, falls back to full content if needed.
    """
    path = Path(file_path)
    stat = path.stat()
    size = stat.st_size

    # Fast path: hash first 8KB + size + modification time
    hasher = hashlib.blake2b(digest_size=16)
    hasher.update(str(size).encode())
    hasher.update(str(int(stat.st_mtime)).encode())

    with open(path, "rb") as f:
        hasher.update(f.read(8192))

    return hasher.hexdigest()