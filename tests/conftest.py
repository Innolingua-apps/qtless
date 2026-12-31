"""Hardware markers: `gpu` tests need a usable CuPy GPU, `oracle` tests need qiskit-aer;
`ai_live` / `ai_local` tests run only with QTLESS_AI_LIVE=1 / QTLESS_AI_LOCAL=1.

Tests declare what they need with a marker instead of skipping themselves, so a skip is
always this file's decision (a test file never skips itself).
`gpu` tests also run in the forced-CPU pass of scripts/check.sh: they ask for the GPU
explicitly (device="gpu"), which QTLESS_DEVICE does not override.
"""
import faulthandler
import importlib.util
import os
import shutil
import sys
import time
from pathlib import Path

import pytest


def _gpu_usable() -> bool:
    try:
        import cupy as cp

        return cp.cuda.runtime.getDeviceCount() > 0
    except Exception:  # noqa: BLE001
        return False


def pytest_collection_modifyitems(config, items):
    have = {"gpu": _gpu_usable(), "oracle": importlib.util.find_spec("qiskit_aer") is not None,
            "needs_mcp_script": shutil.which("qtless-mcp", path=str(Path(sys.executable).parent)) is not None,
            "ai_live": os.environ.get("QTLESS_AI_LIVE") == "1", "ai_local": os.environ.get("QTLESS_AI_LOCAL") == "1"}
    for item in items:
        for name, ok in have.items():
            if not ok and name in item.keywords:
                item.add_marker(pytest.mark.skip(reason=f"needs {name}"))


@pytest.fixture(autouse=True)
def _no_user_ai_config(tmp_path_factory, monkeypatch):
    """Tests never read the person's ~/.config/qtless/ai.toml (its caps and prices)."""
    d = tmp_path_factory.mktemp("aicfg")
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(d / "ai.toml"))
    monkeypatch.setenv("QTLESS_AI_KEYS", str(d / "ai-keys.json"))  # nor the keys typed in its Settings
    monkeypatch.setenv("QTLESS_AI_VERIFIED", str(d / "ai-verified.json"))  # nor which providers passed Test
    monkeypatch.setenv("QTLESS_GPU_LOCK", str(d / "gpu.lock"))  # nor wait on the live server's GPU runs


@pytest.fixture(autouse=True)
def _no_user_home(tmp_path_factory, monkeypatch):
    """Tests never write to the person's ~/.qtless (store, token, GPU lock)."""
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path_factory.mktemp("home") / "qtless"))
    monkeypatch.setenv("QTLESS_WORKSPACE", str(tmp_path_factory.mktemp("ws")))


@pytest.fixture(autouse=True)
def _gpu_lock_released():
    """No test leaves jobs.GPU held: a later test waiting on it would hang the run. A job
    still stopping may hold it briefly, so wait a little before failing; the thread stacks show
    who holds it. A test that starts while it is held fails at once instead of waiting forever."""
    from qtless import jobs

    if not jobs.GPU.acquire(timeout=10):
        pytest.fail("jobs.GPU was already held when this test started (leaked by an earlier test)")
    jobs.GPU.release()
    yield
    deadline = time.monotonic() + 10
    while not jobs.GPU.acquire(timeout=0.1):
        if time.monotonic() > deadline:
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)
            pytest.fail("jobs.GPU is still held 10 s after this test (a leaked job or thread)")
    jobs.GPU.release()
