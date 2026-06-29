import os
import logging
from pathlib import Path
from typing import List, Dict, Any, Set, Optional
from datetime import datetime
from ..contracts.C_discoverer import Discoverer


class File_Discoverer(Discoverer):

    DEFAULT_EXTENSIONS = {"pdf", "docx", "pptx", "txt", "csv", "md"}
    DEFAULT_IGNORED_DIRS = {"node_modules",".git","venv",".venv","__pycache__","build","dist",".idea",".vscode"}

    def __init__(
        self,
        supported_extensions: Optional[Set[str]] = None,
        ignored_directories: Optional[Set[str]] = None,
        ignore_hidden: bool = True
    ):
        self.supported_extensions = (
            {ext.lower().lstrip('.') for ext in supported_extensions}
            if supported_extensions is not None
            else self.DEFAULT_EXTENSIONS
        )
        self.ignored_directories = (
            {d.lower() for d in ignored_directories}
            if ignored_directories is not None
            else self.DEFAULT_IGNORED_DIRS
        )
        self.ignore_hidden = ignore_hidden


    def discover_meta_data(self, path: list[Path]) -> list[dict]:
        pass

    def discover_path(self, path: Path, recursive: bool = True) -> list:
        """Discover files in the given path."""
        path = Path(path).resolve()
        if not os.path.exists(path):
            raise FileNotFoundError(f"The path '{path}' does not exist.")
        if not os.path.isdir(path):
            raise NotADirectoryError(f"The path '{path}' is not a directory.")

        discovered_files = []

        for root, dirs, files in os.walk(path):
            # Filter out ignored directories
            dirs[:] = [d for d in dirs if d.lower() not in self.ignored_directories and (not self.ignore_hidden or not d.startswith('.'))]

            for file in files:
                if self.ignore_hidden and file.startswith('.'):
                    continue
                file_extension = os.path.splitext(file)[1].lower().lstrip('.')
                if file_extension in self.supported_extensions:
                    discovered_files.append(os.path.join(root, file))

            if not recursive:
                break

        return discovered_files






class FileMetaData_discoverer(Discoverer):

    def discover_path(self, path: str, recursive: bool = True) -> list:
        pass

    def discover_meta_data(self, path: list[Path]) -> list[dict]:
        """Discover metadata of the list of pathes given as input from the File_discoverer."""
        metadata_list = []
        for file_path in path:
            try:
                file_stat = os.stat(file_path)
                metadata = {
                    "path": str(file_path),
                    "size": file_stat.st_size,
                    "created": datetime.fromtimestamp(file_stat.st_ctime).isoformat(),
                    "modified": datetime.fromtimestamp(file_stat.st_mtime).isoformat(),
                }
                metadata_list.append(metadata)
            except Exception as e:
                logging.error(f"Error retrieving metadata for {file_path}: {e}")
        return metadata_list



if __name__ == "__main__":
    discoverer = File_Discoverer()
    files = discoverer.discover_path("path/to/directory")
    print(files)

    metadata_discoverer = FileMetaData_discoverer()
    metadata = metadata_discoverer.discover_meta_data(files)
    print(metadata)