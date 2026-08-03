import os
import logging
from pathlib import Path
from typing import Set, Optional
from datetime import datetime
from omnifile.modules.shared.schemas import BasicMetadata

class File_Discoverer:
    def __init__(
        self,
        supported_extensions: Optional[Set[str]] = None,
        ignored_directories: Optional[Set[str]] = None,
        ignore_hidden: bool = True
    ):
        self.ignore_hidden = ignore_hidden
        white_list = {"pdf", "docx", "pptx", "txt", "csv", "md",
                      "jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff"}
        black_list = {
            "node_modules",".git","venv",".venv",
            "__pycache__","build","dist",".idea",".vscode"
        }

        self.supported_extensions = (
            {ext.lower().lstrip('.') for ext in supported_extensions}
            if supported_extensions is not None else white_list
        )
        self.ignored_directories = (
            {d.lower() for d in ignored_directories}
            if ignored_directories is not None else black_list
        )

    def discover_path(self, path: Path, recursive: bool = True):
        """Yield BasicMetadata for every discovered file.

        ``path`` may be a directory (walked, honouring ``recursive`` and the
        ignore lists) or a single file. The single-file case exists so a caller
        can index an explicit selection of files -- e.g. building an evaluation
        corpus from hand-picked documents -- without having to point at a whole
        folder. An unsupported extension yields nothing, exactly as it would
        during a directory walk, rather than raising.
        """
        path = Path(path).resolve()
        if not os.path.exists(path):
            raise FileNotFoundError(f"Path doesn't exist: '{path}'")

        if os.path.isfile(path):
            extension = path.suffix.lower().lstrip(".")
            if extension in self.supported_extensions:
                yield self.get_metadata(path)
            return

        for root, dirs, files in os.walk(path):
            # Prevent os.walk from entering undesired directories
            dirs[:] = [
                d for d in dirs
                if d.lower() not in self.ignored_directories
                and (not self.ignore_hidden or not d.startswith("."))
            ]

            for file in files:
                extension = os.path.splitext(file)[1].lower().lstrip('.')
                if extension in self.supported_extensions:
                    _path = Path(os.path.join(root, file))
                    yield self.get_metadata(_path)

            if not recursive:   
                break

    def get_metadata(self, path: Path) -> BasicMetadata:
        """Get metadata for the given file path"""
        try:
            file_stat = os.stat(path) # file status and metadata
            metadata = BasicMetadata(
                path=path,
                name=path.stem,
                extension=path.suffix.lower().lstrip('.'),
                size_bytes=file_stat.st_size,
                # REVIEW FIX (#16): st_birthtime is Windows/macOS-only; fall back to st_mtime for portability
                created_at=datetime.fromtimestamp(getattr(file_stat, "st_birthtime", file_stat.st_mtime)),
                last_modified=datetime.fromtimestamp(file_stat.st_mtime),
            )
        except Exception as e:
            logging.error(f"Discoverer: Error retrieving metadata for: {path}: {e}")
            metadata = BasicMetadata(
                path=path,
                name=None,
                extension=None,
                size_bytes=None,
                created_at=None,
                last_modified=None
            )
                
        return metadata
