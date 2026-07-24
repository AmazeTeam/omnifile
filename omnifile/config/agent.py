"""Folder-organization agent runtime configuration."""
from __future__ import annotations

from dataclasses import dataclass, field

# File extensions the agent treats as images when profiling/grouping.
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tiff", ".svg"})


@dataclass
class AgentConfig:
    """Tunables for the organization agent; never changes what it decides."""

    # Cap the files considered in one run so the profile/propose steps stay bounded.
    max_files: int = 200
    # Scan subfolders by default? The plan defaults to a single folder.
    recursive: bool = False
    image_extensions: frozenset[str] = field(default_factory=lambda: _IMAGE_EXTS)
