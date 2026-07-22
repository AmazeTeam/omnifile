"""OS integration: open a file/folder, resolve a result's source path."""
from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path


def open_path(target: Path) -> tuple[bool, str]:
    """Open a file or folder with the OS default handler. Never raises."""
    if not target.exists():
        kind = "Folder" if target.suffix == "" else "File"
        return False, f"{kind} no longer exists: {target}"
    try:
        system = platform.system()
        if system == "Windows":
            os.startfile(str(target))  # noqa: S606 - local demo, user-chosen path
        elif system == "Darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
        return True, f"Opened {target.name or target}"
    except Exception as exc:  # noqa: BLE001
        return False, f"Could not open {target}: {exc}"


def document_path(components: dict, job_id: str) -> Path | None:
    """Absolute source path for a result, from the metadata store."""
    try:
        record = components["metadata_db"].get_by_job_id(job_id)
    except Exception:  # noqa: BLE001
        return None
    if record is None or record.basic.path is None:
        return None
    return Path(record.basic.path)
