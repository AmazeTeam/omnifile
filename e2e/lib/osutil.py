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


def browse_folder(initial_dir: str | None = None) -> str | None:
    """Open a native OS folder-picker dialog and return the chosen path, or
    None if cancelled/unavailable. Never raises.

    Uses tkinter, which pops up a real dialog on the machine running this
    process -- only meaningful when the Streamlit server and the browser are
    on the same machine, which the app already assumes (folder paths are
    typed as absolute local paths; see search.py's help text). Falls back to
    None (rather than raising) when Tk can't initialise at all, e.g. a
    headless server with no display.
    """
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        try:
            root.withdraw()
            root.attributes("-topmost", True)
            selected = filedialog.askdirectory(initialdir=initial_dir or None, master=root)
        finally:
            root.destroy()
        return selected or None
    except Exception:  # noqa: BLE001 - no Tk/display available
        return None


def document_path(components: dict, job_id: str) -> Path | None:
    """Absolute source path for a result, from the metadata store."""
    try:
        record = components["metadata_db"].get_by_job_id(job_id)
    except Exception:  # noqa: BLE001
        return None
    if record is None or record.basic.path is None:
        return None
    return Path(record.basic.path)
