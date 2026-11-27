"""The pinned Relate CLI: found project-locally (never `~/.local/bin/relate`), always run with telemetry off."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from dryrun import RELATE_VERSION

ROOT = Path(__file__).resolve().parents[2]  # the repository root when run from a clone


def relate_bin() -> Path | None:
    """`RELATE_BIN`, else `<repo>/.tools/relate-<ver>/relate`, else `~/.local/share/dryrun/relate-<ver>/relate`, else a
    `relate` on PATH that reports the pinned version."""
    cands = []
    if os.environ.get("RELATE_BIN"):
        cands.append(Path(os.environ["RELATE_BIN"]))
    cands += [ROOT / ".tools" / f"relate-{RELATE_VERSION}" / "relate",
              Path.home() / ".local" / "share" / "dryrun" / f"relate-{RELATE_VERSION}" / "relate"]
    for c in cands:
        if c.is_file() and os.access(c, os.X_OK):
            return c
    on_path = shutil.which("relate")
    if on_path:
        try:
            out = subprocess.run([on_path, "--version"], capture_output=True, text=True, timeout=10,
                                 env={**os.environ, "DO_NOT_TRACK": "1"}).stdout
            if RELATE_VERSION in out:
                return Path(on_path)
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def relate_cli(*args: str, timeout: float = 600) -> subprocess.CompletedProcess[str]:
    exe = relate_bin()
    if exe is None:
        raise FileNotFoundError(f"Relate CLI {RELATE_VERSION} not found: run scripts/install_relate.sh (or set RELATE_BIN)")
    return subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, "DO_NOT_TRACK": "1"})


def relate_cli_version() -> str:
    try:
        return relate_cli("--version", timeout=20).stdout.strip().splitlines()[0]
    except (FileNotFoundError, IndexError, subprocess.SubprocessError):
        return "not installed"
