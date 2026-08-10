"""One-shot post-clone setup for OmniFile.

Intended flow for a new user, from a fresh clone:

    python scripts/setup.py

After that, only the two long-running app processes are left to start (see
the "Next steps" the script prints, or README.md's Running section) -- those
stay separate on purpose, they're servers you leave open in two terminals,
not part of installation.

What this does, in order:
  1. Checks Python, and offers to install Node and Docker via your OS's
     package manager (winget / Homebrew / apt-get / dnf / pacman) if
     missing.
  2. Runs `docker compose up -d --wait` to start Postgres. If Docker was
     JUST installed by step 1, this step can't run yet -- Docker Desktop
     needs a one-time manual launch (license accept, WSL2 on Windows) that
     no script can do for you, so the script stops with exactly that one
     instruction and picks up from here on the next run.
  3. Creates .venv and `pip install -e .` into it.
  4. Copies .env.example -> .env if missing, and prompts for GROQ_API_KEYS
     (optional -- Search works without it; Ask, image analysis, and query
     generation don't).
  5. `corepack enable pnpm` + `pnpm install` for the frontend.
  6. Installs Rust via rustup (only needed for the native desktop window;
     `pnpm dev` in a browser works without it -- see README.md's
     Prerequisites table).
  7. If an NVIDIA GPU is present, swaps in a matching CUDA build of torch.

Every step is idempotent -- safe to re-run after fixing something the script
flagged.

Usage:
    python scripts/setup.py               # interactive
    python scripts/setup.py --yes         # no prompts (CI / unattended); GROQ_API_KEYS stays the placeholder
    python scripts/setup.py --skip-rust
    python scripts/setup.py --skip-gpu
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "omnifile" / "apps" / "ui"
VENV_DIR = REPO_ROOT / ".venv"

MIN_PYTHON = (3, 10)
MIN_NODE = 18

# Newest published torch cuXXX wheel index, newest first. A driver's "CUDA
# Version" header is the ceiling it supports, not a version torch must match
# exactly -- pytorch.org only ships a handful of index tags, so we walk down
# from the driver ceiling to the newest tag it's >= to.
TORCH_CUDA_INDEXES = [
    (13, 0, "cu130", "2.13.0"),
    (12, 8, "cu128", "2.10.0"),
    (12, 6, "cu126", "2.9.0"),
    (12, 4, "cu124", "2.6.0"),
    (12, 1, "cu121", "2.4.0"),
    (11, 8, "cu118", "2.4.0"),
]


class SetupError(Exception):
    """Expected, reportable failure -- caught at top level, no traceback shown."""


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def which(exe: str) -> str | None:
    return shutil.which(exe)


def refresh_windows_path() -> None:
    """Re-reads Machine + User PATH from the registry into this process's
    os.environ["PATH"].

    A brand new PowerShell/cmd window is NOT guaranteed to see a PATH change
    an installer just made: Windows consoles are usually spawned by
    `explorer.exe`, which caches its own environment from the last logon (or
    the last WM_SETTINGCHANGE broadcast it happened to act on) and hands that
    stale copy to children it spawns -- "open a new terminal" doesn't
    reliably pick up a registry change without a full log-off or reboot.
    Reading the registry directly sidesteps that inheritance chain entirely
    for the remainder of THIS script's run.
    """
    if platform.system() != "Windows":
        return
    import winreg

    def read_path(root, subkey: str) -> str:
        try:
            with winreg.OpenKey(root, subkey) as key:
                value, _ = winreg.QueryValueEx(key, "Path")
                return value
        except OSError:
            return ""

    machine_path = read_path(winreg.HKEY_LOCAL_MACHINE,
                              r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")
    user_path = read_path(winreg.HKEY_CURRENT_USER, r"Environment")
    combined = ";".join(p for p in (machine_path, user_path) if p)
    if combined:
        os.environ["PATH"] = combined + os.pathsep + os.environ.get("PATH", "")


def resolve_exe(exe: str) -> str:
    """Resolve `exe` to its full path if found, else return it unresolved.

    On Windows, tools installed via Node/npm (corepack, pnpm, npm, npx) are
    `.cmd`/`.bat` shims, not `.exe` files. `subprocess.run(["corepack", ...])`
    fails with WinError 2 ("cannot find the file specified") even though the
    same bare name works fine in a real shell -- CreateProcess resolves `.exe`
    via PATH but not `.cmd`/`.bat`, which need either `shell=True` or the
    fully resolved path (this uses the latter, via shutil.which, which does
    apply PATHEXT). Returning the unresolved name when not found preserves
    the existing "not found" error paths for callers that check `which()`
    first.
    """
    return which(exe) or exe


def confirm(prompt: str, assume_yes: bool, default: bool = False) -> bool:
    if assume_yes:
        return True
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        reply = input(f"{prompt} {suffix} ").strip().lower()
    except EOFError:
        # No stdin to read (e.g. running under a supervisor with no TTY, or
        # input piped in ran out) -- fall back to the step's default instead
        # of crashing with a raw traceback. Same outcome as the user hitting
        # Enter, just without one to actually hit.
        print(f"\n[setup] no input available, using default ({'yes' if default else 'no'}).")
        return default
    if not reply:
        return default
    return reply in ("y", "yes")


def venv_python() -> Path:
    if platform.system() == "Windows":
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def venv_pip(*args: str) -> list[str]:
    return [str(venv_python()), "-m", "pip", *args]


# --------------------------------------------------------------------------
# Step 1: prerequisites -- Python is checked only (already running it);
# Node and Docker are checked, and installed best-effort via each OS's
# native package manager if missing (see install_node / install_docker
# below). Neither can be forced fully silent -- Docker Desktop in particular
# needs a manual first launch -- so both report exactly what's left.
# --------------------------------------------------------------------------

def check_python() -> None:
    if sys.version_info < MIN_PYTHON:
        raise SetupError(
            f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required, found "
            f"{sys.version_info.major}.{sys.version_info.minor}. Install a "
            f"newer Python from https://python.org and re-run with it."
        )
    print(f"[check] Python {platform.python_version()} OK")


def _node_version_ok() -> tuple[bool, str]:
    if which("node") is None:
        return False, ""
    result = run(["node", "--version"])
    match = re.search(r"v(\d+)", result.stdout)
    major = int(match.group(1)) if match else 0
    return major >= MIN_NODE, result.stdout.strip()


def check_node(assume_yes: bool) -> None:
    ok, version = _node_version_ok()
    if ok:
        print(f"[check] Node {version} OK")
        return

    if version:
        print(f"[node] found {version}, but {MIN_NODE}+ is required.")
    else:
        print("[node] not found.")

    if not confirm("[node] Install/upgrade Node via your OS package manager now?",
                    assume_yes, default=True):
        raise SetupError(
            f"Node {MIN_NODE}+ required. Install from https://nodejs.org "
            f"(or nvm/fnm), open a new terminal, and re-run this script."
        )

    install_node()
    refresh_windows_path()

    ok, version = _node_version_ok()
    if not ok:
        raise SetupError(
            f"Node install ran but a {MIN_NODE}+ `node` still isn't on PATH "
            f"in this process, even after refreshing PATH from the registry. "
            f"Fully log out and back in (a new terminal alone isn't always "
            f"enough on Windows), or check that the Node install directory "
            f"was actually added to PATH, then re-run this script."
        )
    print(f"[node] installed: {version}")


def install_node() -> None:
    system = platform.system()

    if system == "Windows":
        if which("winget") is None:
            raise SetupError(
                "winget not found (needs 'App Installer' from the Microsoft "
                "Store on older Windows builds). Install Node manually from "
                "https://nodejs.org instead."
            )
        print("[node] winget install OpenJS.NodeJS.LTS ...")
        result = run(["winget", "install", "-e", "--id", "OpenJS.NodeJS.LTS",
                      "--silent", "--accept-package-agreements",
                      "--accept-source-agreements"])
        # winget exits non-zero for "already installed, no upgrade available"
        # -- that's success from our point of view (Node IS there), just not
        # newly installed by this call. Only a genuine install failure --
        # anything winget didn't itself recognize as already-satisfied --
        # should stop the script.
        already_satisfied = "No available upgrade" in result.stdout or "already installed" in result.stdout.lower()
        if result.returncode != 0 and not already_satisfied:
            raise SetupError(f"winget install failed:\n{result.stdout}\n{result.stderr}")

    elif system == "Darwin":
        if which("brew") is None:
            raise SetupError(
                "Homebrew not found. Install it from https://brew.sh, then "
                "re-run this script -- or install Node manually from "
                "https://nodejs.org."
            )
        print("[node] brew install node ...")
        result = run(["brew", "install", "node"])
        if result.returncode != 0:
            raise SetupError(f"brew install failed:\n{result.stdout}\n{result.stderr}")

    else:  # Linux
        if which("apt-get"):
            print("[node] installing via NodeSource + apt-get (needs sudo)...")
            setup_script = run(["curl", "-fsSL", "https://deb.nodesource.com/setup_22.x"])
            if setup_script.returncode != 0:
                raise SetupError("could not download the NodeSource setup script.")
            result = subprocess.run(["sudo", "-E", "bash", "-"],
                                     input=setup_script.stdout, text=True)
            if result.returncode != 0:
                raise SetupError("NodeSource setup script failed; see output above.")
            result = subprocess.run(["sudo", "apt-get", "install", "-y", "nodejs"])
            if result.returncode != 0:
                raise SetupError("apt-get install nodejs failed; see output above.")
        elif which("dnf"):
            print("[node] installing via dnf module (needs sudo)...")
            result = subprocess.run(["sudo", "dnf", "module", "install", "-y", "nodejs:22"])
            if result.returncode != 0:
                raise SetupError("dnf install failed; see output above.")
        elif which("pacman"):
            print("[node] installing via pacman (needs sudo)...")
            result = subprocess.run(["sudo", "pacman", "-Sy", "--noconfirm", "nodejs", "npm"])
            if result.returncode != 0:
                raise SetupError("pacman install failed; see output above.")
        else:
            raise SetupError(
                "No supported package manager found (apt-get/dnf/pacman). "
                "Install Node manually via nvm (https://github.com/nvm-sh/nvm) "
                "or https://nodejs.org."
            )


def _docker_ready() -> bool:
    if which("docker") is None:
        return False
    return run(["docker", "info"]).returncode == 0


def check_docker(assume_yes: bool) -> None:
    if _docker_ready():
        print(f"[check] Docker OK: {run(['docker', '--version']).stdout.strip()}")
        return

    if which("docker") is not None:
        print("[docker] `docker` is installed but the daemon isn't reachable.")
        raise SetupError(
            "Start Docker Desktop (or, on Linux, `sudo systemctl start "
            "docker`) and re-run this script."
        )

    if not confirm("[docker] Docker not found. Attempt to install it now?",
                    assume_yes, default=True):
        raise SetupError(
            "Docker required for the database. Install Docker Desktop from "
            "https://www.docker.com/products/docker-desktop/ (or a local "
            "PostgreSQL with pgvector, see README.md), then re-run this script."
        )

    install_docker()
    raise SetupError(
        "Docker installed, but it needs a one-time manual step this script "
        "can't do for you: launch Docker Desktop (accept its license, let it "
        "finish starting -- on Windows it may also need a reboot for WSL2), "
        "then run `docker compose up -d --wait` and re-run this script."
    )


def install_docker() -> None:
    system = platform.system()

    if system == "Windows":
        if which("winget") is None:
            raise SetupError(
                "winget not found. Install Docker Desktop manually from "
                "https://www.docker.com/products/docker-desktop/."
            )
        print("[docker] winget install Docker.DockerDesktop ...")
        print("[docker] NOTE: this installs the app but cannot launch or "
              "license-accept it for you, and Windows needs WSL2 (the "
              "installer will prompt for it, or run `wsl --install` yourself).")
        result = run(["winget", "install", "-e", "--id", "Docker.DockerDesktop",
                      "--silent", "--accept-package-agreements",
                      "--accept-source-agreements"])
        if result.returncode != 0:
            raise SetupError(f"winget install failed:\n{result.stdout}\n{result.stderr}")

    elif system == "Darwin":
        if which("brew") is None:
            raise SetupError(
                "Homebrew not found. Install it from https://brew.sh, then "
                "re-run this script -- or install Docker Desktop manually "
                "from https://www.docker.com/products/docker-desktop/."
            )
        print("[docker] brew install --cask docker ...")
        result = run(["brew", "install", "--cask", "docker"])
        if result.returncode != 0:
            raise SetupError(f"brew install failed:\n{result.stdout}\n{result.stderr}")

    else:  # Linux
        print("[docker] installing via the official convenience script (needs sudo)...")
        script = run(["curl", "-fsSL", "https://get.docker.com"])
        if script.returncode != 0:
            raise SetupError("could not download https://get.docker.com.")
        result = subprocess.run(["sudo", "sh", "-"], input=script.stdout, text=True)
        if result.returncode != 0:
            raise SetupError("Docker install script failed; see output above.")
        user = os.environ.get("USER", "")
        result = subprocess.run(["sudo", "usermod", "-aG", "docker", user])
        if result.returncode == 0:
            print(f"[docker] added {user} to the docker group -- log out and back in "
                  f"for this to take effect (or `newgrp docker` for the current shell).")


def start_database() -> None:
    """Runs `docker compose up -d --wait` -- by this point check_docker()
    has already confirmed the daemon is installed and reachable, so this
    just starts (or confirms already-running) the postgres service defined
    in docker-compose.yml. Blocks until Postgres actually accepts
    connections (the --wait flag + the compose healthcheck), so nothing
    downstream races a database that's still initialising.
    """
    print("[database] docker compose up -d --wait ...")
    result = subprocess.run(["docker", "compose", "up", "-d", "--wait"], cwd=REPO_ROOT)
    if result.returncode != 0:
        raise SetupError(
            "`docker compose up -d --wait` failed; see output above. Common "
            "cause: another Postgres already owns port 5432 -- see "
            "docs/DOCKER.md#if-you-already-have-postgresql-on-5432 for the fix."
        )
    print("[database] postgres is up and healthy")
    print("[check] docker compose postgres service is up")


# --------------------------------------------------------------------------
# Step 2: Python venv + backend deps
# --------------------------------------------------------------------------

def setup_backend() -> None:
    if not venv_python().exists():
        print(f"[backend] creating venv at {VENV_DIR}...")
        result = run([sys.executable, "-m", "venv", str(VENV_DIR)])
        if result.returncode != 0:
            raise SetupError(f"venv creation failed:\n{result.stderr}")
    else:
        print("[backend] .venv already exists, reusing it")

    print("[backend] pip install -e . (this can take a few minutes on first run)...")
    result = subprocess.run(venv_pip("install", "-e", str(REPO_ROOT)))
    if result.returncode != 0:
        raise SetupError(f"pip install -e . failed (exit {result.returncode}); see output above.")
    print("[backend] dependencies installed")


# --------------------------------------------------------------------------
# Step 3: .env
# --------------------------------------------------------------------------

def setup_env_file(assume_yes: bool) -> None:
    env_path = REPO_ROOT / ".env"
    example_path = REPO_ROOT / ".env.example"

    if env_path.exists():
        print("[env] .env already exists, leaving it untouched")
        return

    print("[env] creating .env from .env.example")
    shutil.copyfile(example_path, env_path)

    if assume_yes:
        print("[env] --yes passed: leaving GROQ_API_KEYS as the .env.example "
              "placeholder. Search works without a real key; Ask/image "
              "analysis/query generation need one from "
              "https://console.groq.com/keys added to .env later.")
        return

    print(
        "\n[env] Ask, image analysis, and query generation need a free Groq "
        "API key (https://console.groq.com/keys). Search works without one."
    )
    key = input("[env] Paste a Groq API key now, or press Enter to skip: ").strip()
    if not key:
        print("[env] skipped -- add GROQ_API_KEYS to .env later when you have one.")
        return

    text = env_path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^GROQ_API_KEYS=.*$", f"GROQ_API_KEYS={key}", text, count=1)
    env_path.write_text(text, encoding="utf-8")
    print("[env] GROQ_API_KEYS written to .env")


# --------------------------------------------------------------------------
# Step 4: frontend
# --------------------------------------------------------------------------

def setup_frontend() -> None:
    if which("pnpm") is not None:
        print("[frontend] pnpm already on PATH, skipping corepack enable")
    else:
        print("[frontend] corepack enable pnpm...")
        result = run([resolve_exe("corepack"), "enable", "pnpm"])
        if result.returncode != 0:
            # corepack prints its own errors to stdout, not stderr. The most
            # common cause on Windows: Node installed under Program Files,
            # and corepack needs write access there to place the pnpm shim --
            # an EPERM here means "re-run from an Administrator terminal",
            # not a script bug.
            output = (result.stdout.strip() or result.stderr.strip())
            raise SetupError(
                f"`corepack enable pnpm` failed:\n{output}\n"
                f"On Windows this is usually a permissions issue -- close "
                f"this terminal, reopen one as Administrator, and re-run "
                f"this script. Otherwise install pnpm manually: "
                f"https://pnpm.io/installation"
            )
        if which("pnpm") is None:
            raise SetupError(
                "corepack reported success but pnpm still isn't on PATH in "
                "this process. Close and reopen your terminal and re-run "
                "this script."
            )

    print("[frontend] pnpm install (omnifile/apps/ui)...")
    result = subprocess.run([resolve_exe("pnpm"), "install"], cwd=UI_DIR)
    if result.returncode != 0:
        raise SetupError(f"pnpm install failed (exit {result.returncode}); see output above.")
    print("[frontend] dependencies installed")


# --------------------------------------------------------------------------
# Step 5: Rust
# --------------------------------------------------------------------------

def rust_already_installed() -> bool:
    if which("cargo") is None:
        return False
    return run(["cargo", "--version"]).returncode == 0


def check_windows_cpp_build_tools() -> bool:
    """Best-effort check for the MSVC linker rustc needs on Windows.

    `shutil.which("link.exe")` is NOT reliable on its own: Git for Windows
    ships its own unrelated `link.exe` (a POSIX hardlink utility) under
    `Git\\usr\\bin`, which resolves first on PATH for anyone with Git
    installed and produces a false "build tools present" result -- rustc
    then fails later with "linker `link.exe` not found" as if this check
    had never run. Only trust a `link.exe` that resolves outside a `Git`
    path; otherwise defer to vswhere, which actually queries installed VS
    workloads instead of guessing from a filename.
    """
    link_path = which("link.exe")
    if link_path and "\\Git\\" not in link_path and "/Git/" not in link_path:
        return True
    vswhere = which("vswhere") or r"C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"
    if not os.path.exists(vswhere):
        return False
    result = run([vswhere, "-latest", "-products", "*",
                  "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                  "-property", "installationPath"])
    return result.returncode == 0 and bool(result.stdout.strip())


def install_rust(assume_yes: bool) -> None:
    if rust_already_installed():
        print(f"[rust] already installed: {run(['cargo', '--version']).stdout.strip()}")
    elif which("rustup"):
        print("[rust] rustup found, installing default toolchain...")
        result = run(["rustup", "default", "stable"])
        if result.returncode != 0:
            raise SetupError(f"rustup default stable failed:\n{result.stderr}")
        print("[rust] stable toolchain installed.")
    else:
        print(
            "\n[rust] Only needed for the native desktop window (`pnpm tauri "
            "dev`). You can skip this and run the browser UI instead "
            "(`pnpm dev`) -- everything works except the native folder picker."
        )
        if not confirm("[rust] Install Rust via rustup now?", assume_yes, default=True):
            print("[rust] skipped. Install later from https://rustup.rs when ready.")
            return

        if platform.system() == "Windows":
            _install_rust_windows()
        else:
            _install_rust_unix()

        if not rust_already_installed():
            raise SetupError(
                "rustup ran but `cargo` still isn't on PATH in this process. "
                "Close and reopen your terminal (rustup edits PATH via a shell "
                "profile / registry entry only new shells pick up) -- cargo "
                "should then be available."
            )
        print(f"[rust] installed: {run(['cargo', '--version']).stdout.strip()}")

    # Runs every time, not just on a fresh rustup install: Rust and the MSVC
    # linker are installed independently, so "cargo already there" says
    # nothing about whether the C++ build tools are. This exact gap once let
    # `pnpm tauri dev` fail with "linker `link.exe` not found" despite this
    # function reporting success, because cargo being present short-circuited
    # before the build-tools check ever ran.
    if platform.system() == "Windows" and not check_windows_cpp_build_tools():
        ensure_windows_cpp_build_tools(assume_yes)


def ensure_windows_cpp_build_tools(assume_yes: bool) -> None:
    print(
        "\n[rust] No MSVC C++ build tools detected. `pnpm tauri dev` needs "
        "the 'Desktop development with C++' workload to link the native "
        "app -- this is a multi-GB download and can take a while."
    )
    if not confirm("[rust] Install it now via winget?", assume_yes, default=True):
        print(
            "[rust] skipped. Install manually from "
            "https://visualstudio.microsoft.com/visual-cpp-build-tools/ "
            "(check 'Desktop development with C++'), or run `pnpm dev` "
            "instead -- it needs none of this."
        )
        return

    if which("winget") is None:
        print(
            "[rust] winget not found. Install manually from "
            "https://visualstudio.microsoft.com/visual-cpp-build-tools/ "
            "(check 'Desktop development with C++')."
        )
        return

    print("[rust] winget install Microsoft.VisualStudio.2022.BuildTools "
          "(silent, VC++ workload)...")
    result = run([
        "winget", "install", "--id", "Microsoft.VisualStudio.2022.BuildTools",
        "--silent", "--accept-package-agreements", "--accept-source-agreements",
        "--override",
        "--wait --quiet --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended",
    ])
    already_satisfied = "No available upgrade" in result.stdout or "already installed" in result.stdout.lower()
    if result.returncode != 0 and not already_satisfied:
        print(
            f"[rust] winget install failed:\n{result.stdout}\n{result.stderr}\n"
            f"Install manually instead: "
            f"https://visualstudio.microsoft.com/visual-cpp-build-tools/"
        )
        return

    # Unlike Node/Docker, this doesn't need refresh_windows_path(): rustc
    # locates the MSVC linker via the Visual Studio installation registry
    # (the same mechanism vswhere queries), not via PATH, so no shell
    # restart is needed for `cargo build` to find it.
    if check_windows_cpp_build_tools():
        print("[rust] C++ build tools installed and detected.")
    else:
        print(
            "[rust] winget reported success but the build tools still "
            "aren't detected. This can be a slow post-install registration "
            "-- try `pnpm tauri dev` anyway, or re-run this script."
        )


def _install_rust_unix() -> None:
    print("[rust] downloading rustup-init.sh...")
    try:
        with urllib.request.urlopen("https://sh.rustup.rs", timeout=30) as resp:
            script = resp.read()
    except OSError as exc:
        raise SetupError(f"could not reach https://sh.rustup.rs: {exc}")

    print("[rust] running rustup-init (non-interactive, default profile)...")
    result = subprocess.run(
        ["sh", "-s", "--", "-y", "--default-toolchain", "stable"],
        input=script, capture_output=True,
    )
    if result.returncode != 0:
        raise SetupError(f"rustup-init failed:\n{result.stderr.decode(errors='replace')}")

    cargo_bin = os.path.expanduser("~/.cargo/bin")
    os.environ["PATH"] = cargo_bin + os.pathsep + os.environ.get("PATH", "")


def _install_rust_windows() -> None:
    import tempfile

    print("[rust] downloading rustup-init.exe...")
    url = "https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe"
    tmp_path = os.path.join(tempfile.gettempdir(), "rustup-init.exe")
    try:
        urllib.request.urlretrieve(url, tmp_path)
    except OSError as exc:
        raise SetupError(f"could not download rustup-init.exe: {exc}")

    print("[rust] running rustup-init (non-interactive, default profile)...")
    result = run([tmp_path, "-y", "--default-toolchain", "stable"])
    if result.returncode != 0:
        raise SetupError(f"rustup-init.exe failed:\n{result.stderr}")

    cargo_bin = os.path.expanduser(r"~\.cargo\bin")
    os.environ["PATH"] = cargo_bin + os.pathsep + os.environ.get("PATH", "")


# --------------------------------------------------------------------------
# Step 6: GPU torch
# --------------------------------------------------------------------------

def detect_cuda_ceiling() -> tuple[int, int] | None:
    if which("nvidia-smi") is None:
        return None
    result = run(["nvidia-smi"])
    if result.returncode != 0:
        return None
    match = re.search(r"CUDA Version:\s*(\d+)\.(\d+)", result.stdout)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def pick_torch_index(ceiling: tuple[int, int]) -> tuple[str, str]:
    for major, minor, tag, torch_version in TORCH_CUDA_INDEXES:
        if ceiling >= (major, minor):
            return tag, torch_version
    raise SetupError(
        f"driver reports CUDA {ceiling[0]}.{ceiling[1]}, older than any "
        f"published torch CUDA build this script knows about. Update your "
        f"NVIDIA driver, or install torch manually from "
        f"https://pytorch.org/get-started/locally/"
    )


def install_gpu_torch(assume_yes: bool) -> None:
    ceiling = detect_cuda_ceiling()
    if ceiling is None:
        print("[gpu] no NVIDIA GPU / driver detected (nvidia-smi missing or "
              "failed) -- staying on CPU-only torch.")
        return

    print(f"[gpu] driver supports up to CUDA {ceiling[0]}.{ceiling[1]}")
    tag, torch_version = pick_torch_index(ceiling)
    print(f"[gpu] selected torch=={torch_version}+{tag}")

    python = str(venv_python())
    check = run([python, "-c",
                 "import torch; print(torch.__version__, torch.cuda.is_available())"])
    if check.returncode == 0:
        parts = (check.stdout.strip().split(None, 1) + ["False"])[:2]
        current_version, cuda_available = parts
        if tag in current_version and cuda_available == "True":
            print(f"[gpu] already installed and CUDA-enabled: {current_version}")
            return

    if not confirm(f"[gpu] install torch=={torch_version}+{tag} for ~6x "
                    f"embedding throughput (replaces CPU-only torch)?",
                    assume_yes, default=True):
        print("[gpu] skipped. Staying on whatever torch build is currently installed.")
        return

    # --force-reinstall: pip resolves by version number alone, ignoring the
    # +cpu/+cuXXX local suffix, so without this flag it reports "already
    # satisfied" and installs nothing. See README.md's GPU acceleration section.
    # --timeout/--retries: the wheel is ~2GB (bundles the CUDA runtime); pip's
    # default 15s read timeout trips on ordinary connections well before that
    # finishes, so this needs to be generous, not just retried.
    cmd = [
        python, "-m", "pip", "install",
        "--index-url", f"https://download.pytorch.org/whl/{tag}",
        f"torch=={torch_version}",
        "--force-reinstall",
        "--timeout", "120",
        "--retries", "5",
    ]
    print(f"[gpu] running: {' '.join(cmd)}")
    print("[gpu] this is a ~2GB download (bundles the CUDA runtime) -- can "
          "take a while on an ordinary connection.")

    result = None
    for attempt in range(1, 3):
        result = subprocess.run(cmd)
        if result.returncode == 0:
            break
        # A `WinError 32` (file in use) right after a big download is almost
        # always Windows Defender (or another AV) still scanning the .whl
        # pip just wrote to TEMP -- retrying once, after it lets go, usually
        # succeeds without any other change.
        if attempt == 1:
            print(f"[gpu] install attempt {attempt} failed, retrying once "
                  f"(common transient cause on Windows: antivirus still "
                  f"scanning the downloaded wheel)...")

    if result is None or result.returncode != 0:
        print(
            "[gpu] GPU torch install failed after retrying -- likely your "
            "connection timing out on the ~2GB download, or it's still "
            "AV-locked. This step is optional: the app already works on the "
            "CPU-only torch from the backend install, just slower on "
            "embeddings. Re-run `python scripts/setup.py` later (once on a "
            "faster/more stable connection) to retry just this step -- every "
            "earlier step is already done and will be skipped -- or install "
            "manually, see README.md's GPU acceleration section."
        )
        return

    verify = run([python, "-c",
                  "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"])
    if verify.returncode != 0 or "True" not in verify.stdout:
        raise SetupError(
            f"torch installed but torch.cuda.is_available() is False:\n"
            f"{verify.stdout}{verify.stderr}\n"
            f"Check that your driver actually matches CUDA {tag}, and that no "
            f"other torch install is shadowing this one."
        )
    print(f"[gpu] verified: {verify.stdout.strip()}")


# --------------------------------------------------------------------------

def print_next_steps() -> None:
    py = venv_python()
    activate = (r".venv\Scripts\Activate.ps1" if platform.system() == "Windows"
                else "source .venv/bin/activate")
    print(f"""
Setup complete. To run OmniFile:

  {activate}
  python -m uvicorn omnifile.apps.api.main:app --port 8000     # terminal 1

  cd omnifile/apps/ui && pnpm tauri dev                        # terminal 2
  # or: pnpm dev   (browser, no Rust/native window needed)

First backend start takes a while -- it loads the embedding model.
Confirm it's up: curl http://127.0.0.1:8000/health
""")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                      formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true",
                         help="skip interactive confirmations")
    parser.add_argument("--skip-rust", action="store_true")
    parser.add_argument("--skip-gpu", action="store_true")
    args = parser.parse_args()

    steps = [
        ("python", check_python),
        ("node", lambda: check_node(args.yes)),
        ("docker", lambda: check_docker(args.yes)),
        ("database", start_database),
        ("backend", setup_backend),
        ("env", lambda: setup_env_file(args.yes)),
        ("frontend", setup_frontend),
    ]
    if not args.skip_rust:
        steps.append(("rust", lambda: install_rust(args.yes)))
    if not args.skip_gpu:
        steps.append(("gpu", lambda: install_gpu_torch(args.yes)))

    failures = []
    for name, step in steps:
        try:
            step()
        except SetupError as exc:
            print(f"[{name}] ERROR: {exc}", file=sys.stderr)
            failures.append(name)
            if name in ("python", "node", "docker", "backend"):
                # Nothing downstream can succeed without these.
                break

    if failures:
        print(f"\nSetup stopped with issues in: {', '.join(failures)}. "
              f"Fix the error above and re-run -- earlier steps are "
              f"idempotent and will be skipped.", file=sys.stderr)
        return 1

    print_next_steps()
    return 0


if __name__ == "__main__":
    sys.exit(main())
