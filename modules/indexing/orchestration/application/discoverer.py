import os
import logging
from pathlib import Path
from typing import List, Dict, Any, Set, Optional
from datetime import datetime

logger = logging.getLogger(__name__)

class FileDiscoverer:
    """
    Discovers files within local directories based on file extensions and folder exclude lists.
    """
    DEFAULT_EXTENSIONS = {"pdf", "docx", "pptx", "txt", "csv", "md"}
    DEFAULT_IGNORED_DIRS = {
        "node_modules",
        ".git",
        "venv",
        ".venv",
        "__pycache__",
        "build",
        "dist",
        ".idea",
        ".vscode"
    }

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

    def discover(self, root_path: Path | str, recursive: bool = True) -> List[Dict[str, Any]]:
        """
        Discovers files in root_path matching supported_extensions, avoiding ignored_directories.
        
        Args:
            root_path: The directory path to scan.
            recursive: Whether to walk directories recursively.
            
        Returns:
            A list of file metadata dictionaries.  
        """
        path = Path(root_path).resolve()
        if not path.exists():
            raise FileNotFoundError(f"The path '{path}' does not exist.")
        if not path.is_dir():
            raise NotADirectoryError(f"The path '{path}' is not a directory.")

        discovered_files = []

        if recursive:
            try:
                for dirpath, dirnames, filenames in os.walk(path): 
                    # Modify dirnames in-place to prevent os.walk from entering ignored or hidden directories
                    i = len(dirnames) - 1
                    while i >= 0:
                        d = dirnames[i]
                        if d.lower() in self.ignored_directories or (self.ignore_hidden and d.startswith('.')):
                            dirnames.pop(i)
                        i -= 1

                    for f in filenames:
                        if self.ignore_hidden and f.startswith('.'):
                            continue
                        
                        file_path = Path(dirpath) / f
                        ext = file_path.suffix.lower().lstrip('.')
                        if ext in self.supported_extensions:
                            metadata = self._get_file_metadata(file_path)
                            if metadata:
                                discovered_files.append(metadata)
            except PermissionError as e:
                logger.warning(f"Permission denied walking directory '{path}': {e}")
        else:
            try:
                for entry in os.scandir(path):
                    if entry.is_file():
                        if self.ignore_hidden and entry.name.startswith('.'):
                            continue
                        file_path = Path(entry.path)
                        ext = file_path.suffix.lower().lstrip('.')
                        if ext in self.supported_extensions:
                            metadata = self._get_file_metadata(file_path)
                            if metadata:
                                discovered_files.append(metadata)
            except PermissionError as e:
                logger.warning(f"Permission denied reading directory '{path}': {e}")

        return discovered_files

    def _get_file_metadata(self, file_path: Path) -> Optional[Dict[str, Any]]:
        try:
            stat = file_path.stat()
            return {
                "path": str(file_path),
                "name": file_path.name,
                "extension": file_path.suffix.lower().lstrip('.'),
                "size_bytes": stat.st_size,
                "last_modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                "created_at": datetime.fromtimestamp(stat.st_ctime).isoformat(),
            }
        except Exception as e:
            logger.warning(f"Error reading metadata for file '{file_path}': {e}")
            return None

            
if __name__ == "__main__":
    try:
        files = FileDiscoverer().discover("C:/Users/Marawan Ragab/Desktop/test", recursive=True)
        for i in files:
            print(i)
    except FileNotFoundError as e:
        print(f"Skipping local testing: {e}")

#clean this class
#use hash to remove dublicates
