"""What produced a run: enough to re-execute it and to explain a difference later."""
from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import sys
from pathlib import Path

import numpy as np

from . import __version__
from .device import Device

_REPO = Path(__file__).resolve().parent.parent


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(_REPO), *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def collect(device: Device) -> dict:
    # git and uv.lock describe qtless only in its own source tree: installed into site-packages,
    # `git -C` would find whatever repository the venv sits in.
    commit = _git("rev-parse", "HEAD") if (_REPO / ".git").exists() else None
    if commit:
        dirty = bool(_git("status", "--porcelain", "--untracked-files=no"))
    else:  # no checkout (a container image): the build records them (Dockerfile)
        commit = os.environ.get("QTLESS_GIT_COMMIT") or None
        dirty = {"0": False, "1": True}.get(os.environ.get("QTLESS_GIT_DIRTY", "")) if commit else None
    lock = _REPO / "uv.lock" if (_REPO / "pyproject.toml").is_file() else None
    p = {
        "qtless": __version__,
        "git_commit": commit,
        "git_dirty": dirty,
        "uv_lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest() if lock and lock.exists() else None,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "numpy": np.__version__,
        "device": {"name": device.name, "is_gpu": device.is_gpu, "memory_bytes": device.memory_bytes,
                   "budget_source": device.budget_source},
        "cupy": None, "cuda_runtime": None, "cuda_driver": None, "cuquantum": None,
    }
    if device.is_gpu:
        try:
            import cupy

            p["cupy"] = cupy.__version__
            p["cuda_runtime"] = cupy.cuda.runtime.runtimeGetVersion()
            p["cuda_driver"] = cupy.cuda.runtime.driverGetVersion()
            import cuquantum

            p["cuquantum"] = cuquantum.__version__
        except Exception:  # noqa: BLE001 - provenance must never fail a run
            pass
    return p
