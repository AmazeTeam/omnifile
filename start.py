"""Dev launcher: starts the backend and the desktop frontend together.

Usage:
    python start.py

What it does, and why:
    Starts apps/api (uvicorn) and the Tauri desktop shell (`pnpm tauri dev`)
    as two independent subprocesses, back to back, without waiting for
    either to finish starting before launching the other. The frontend/window
    appears as soon as Vite + Tauri are ready -- typically a few seconds --
    regardless of how long the backend takes, instead of the two being
    launched sequentially and the window waiting on a fully-started backend
    it doesn't actually need yet (the embedding model now loads in the
    background anyway, see local_embedding.py). Once the window is up, it
    shows "Backend unavailable" (NavRail.tsx) until /health responds --
    use-backend-health.ts polls every second while unreachable, so that
    clears on its own within ~1s of the backend actually coming up, no
    manual reload needed.

    This script's own /health polling below is just user-facing terminal
    feedback for the same wait -- the frontend's polling is what the UI
    itself relies on.

Assumes PostgreSQL is already up (`docker compose up -d --wait`) and
dependencies are installed (`.venv` for the backend, `pnpm install` for the
frontend) -- see README.md / CLAUDE.md for first-time setup.
"""
from __future__ import annotations

import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.error import URLError

REPO_ROOT = Path(__file__).resolve().parent
UI_DIR = REPO_ROOT / "omnifile" / "apps" / "ui"
BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8000
HEALTH_URL = f"http://{BACKEND_HOST}:{BACKEND_PORT}/health"
POLL_INTERVAL_S = 1.0
SLOW_STARTUP_HINT_S = 30.0


def _venv_python() -> str:
    """The project's .venv interpreter, not whatever `python` resolves to on
    PATH -- running the backend under the wrong interpreter is a recurring
    source of "works on my machine" confusion in this repo."""
    candidates = [
        REPO_ROOT / ".venv" / "Scripts" / "python.exe",  # Windows
        REPO_ROOT / ".venv" / "bin" / "python",  # macOS/Linux
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    print(f"[start.py] No .venv found at {REPO_ROOT / '.venv'}, falling back to {sys.executable}")
    return sys.executable


def _require_pnpm() -> None:
    if shutil.which("pnpm") is None:
        print("[start.py] pnpm not found on PATH -- install it first (see README.md).")
        sys.exit(1)


def _backend_reachable() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=1) as response:
            return response.status == 200
    except (URLError, OSError, TimeoutError):
        return False


def main() -> int:
    _require_pnpm()

    print("[start.py] starting backend (uvicorn, apps/api) ...")
    backend = subprocess.Popen(
        [
            _venv_python(),
            "-m",
            "uvicorn",
            "omnifile.apps.api.main:app",
            "--host",
            BACKEND_HOST,
            "--port",
            str(BACKEND_PORT),
        ],
        cwd=REPO_ROOT,
    )

    # Launched immediately after, not awaited on the backend above -- the
    # whole point is the window appearing as fast as possible, independent
    # of backend readiness.
    print("[start.py] starting frontend (pnpm tauri dev) ...")
    frontend = subprocess.Popen("pnpm tauri dev", cwd=UI_DIR, shell=True)

    procs = [("backend", backend), ("frontend", frontend)]

    def shutdown(*_args) -> None:
        print("\n[start.py] stopping...")
        for name, proc in procs:
            if proc.poll() is None:
                proc.terminate()
        for name, proc in procs:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                print(f"[start.py] {name} didn't stop in time, killing it")
                proc.kill()
        sys.exit(0)

    signal.signal(signal.SIGINT, shutdown)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, shutdown)

    print(f"[start.py] waiting for backend at {HEALTH_URL} ...")
    start = time.monotonic()
    hinted = False
    while not _backend_reachable():
        for name, proc in procs:
            if proc.poll() is not None:
                print(f"[start.py] {name} exited early (code {proc.returncode}); stopping.")
                shutdown()
                return 1

        elapsed = time.monotonic() - start
        print(f"\r[start.py] waiting for backend... {elapsed:0.0f}s", end="", flush=True)
        if elapsed > SLOW_STARTUP_HINT_S and not hinted:
            hinted = True
            print(
                "\n[start.py] still waiting -- is PostgreSQL running? "
                "(docker compose up -d --wait)"
            )
        time.sleep(POLL_INTERVAL_S)

    print(f"\r[start.py] backend ready after {time.monotonic() - start:0.1f}s{' ' * 10}")

    # Both processes now just run until the window is closed, either process
    # exits, or the user hits Ctrl+C (handled by shutdown() above).
    while True:
        for name, proc in procs:
            if proc.poll() is not None:
                print(f"[start.py] {name} exited (code {proc.returncode}); stopping.")
                shutdown()
                return proc.returncode or 0
        time.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    sys.exit(main())
