@echo off
REM Double-click this file (or run it from a terminal) to launch OmniFile:
REM the FastAPI backend and the Tauri desktop app, each in its own window.
REM Postgres is assumed to already be running as a native service.

set "REPO_ROOT=%~dp0"

echo Starting backend on http://127.0.0.1:8000 ...
start "OmniFile Backend" cmd /k "cd /d "%REPO_ROOT%" && "D:\miniconda3\envs\omnifile\python.exe" -m uvicorn omnifile.apps.api.main:app --port 8000"

echo Starting desktop app ...
start "OmniFile Desktop" cmd /k "cd /d "%REPO_ROOT%omnifile\apps\ui" && pnpm tauri dev"

echo.
echo Both are launching in their own windows. Close either window (or Ctrl+C
echo inside it) to stop that process; this window can be closed now.
