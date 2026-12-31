"""Array-backend selection and device memory budgets.

qtless's dense kernels are written against the NumPy API. On a machine with an
NVIDIA (CUDA) or AMD (ROCm) GPU and CuPy installed, the same code runs on the
GPU by swapping the array module.
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
from dataclasses import dataclass

import numpy as np

# Consumer GPUs the planner can budget for without the hardware attached.
PROFILES_GB = {
    "rtx3060": 12,
    "rtx4060ti": 16,
    "rtx4070tisuper": 16,
    "rtx4080": 16,
    "rx7900xtx": 24,
    "rtx3090": 24,
    "rtx4090": 24,
    "rtx5090": 32,
    # NVIDIA GB10 (DGX Spark class): Blackwell GPU sharing 128 GB of unified
    # LPDDR5X with the ARM CPU, so the state vector can use most of system memory.
    "gb10": 128,
}


@dataclass
class Device:
    name: str
    xp: object  # numpy or cupy module
    memory_bytes: int
    is_gpu: bool
    unified: bool = False  # GPU shares system memory with the CPU (integrated, e.g. GB10)
    # Where memory_bytes came from, for the planner to quote:
    budget_source: str = ""  # cudaMemGetInfo | MemAvailable | cgroup limit | profile | a _host_memory source
    available_bytes: int = 0  # before the reserve
    reserve_bytes: int = 0  # held back for other processes (QTLESS_RESERVE_GB)
    live_bytes: int | None = None  # profiles only: the live budget of the device actually here

    def asarray(self, a, dtype=None):
        return self.xp.asarray(a, dtype=dtype)

    def to_host(self, a) -> np.ndarray:
        return a.get() if hasattr(a, "get") else np.asarray(a)

    def max_statevector_qubits(self, dtype=np.complex64, headroom: float = 0.9) -> int:
        """Largest n whose 2^n amplitudes fit (in-place kernels need no second copy)."""
        item = np.dtype(dtype).itemsize
        n = 0
        while (2 ** (n + 1)) * item <= self.memory_bytes * headroom:
            n += 1
        return n


def _vm_stat_available() -> int | None:
    """macOS: free, speculative and inactive pages, what a new allocation can take without swapping."""
    try:
        text = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=5, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    size = re.search(r"page size of (\d+) bytes", text)
    pages = re.findall(r"^Pages (?:free|inactive|speculative):\s+(\d+)", text, re.M)
    return int(size[1]) * sum(map(int, pages)) if size and pages else None


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                             "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]


def _windows_available() -> int | None:
    status = _MemoryStatusEx(dwLength=ctypes.sizeof(_MemoryStatusEx))
    return status.ullAvailPhys if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None


def _host_memory() -> tuple[int, str]:
    """Available memory where /proc/meminfo is missing, and where the number came from."""
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_AVPHYS_PAGES"), "free pages"
    except (ValueError, OSError, AttributeError):
        pass
    if sys.platform == "darwin" and (b := _vm_stat_available()):
        return b, "vm_stat"
    if sys.platform == "win32" and (b := _windows_available()):
        return b, "GlobalMemoryStatusEx"
    return 8 * 2**30, "an assumed size"


def _is_unified(props: dict) -> bool:
    """True for a GPU that allocates from system memory (cudaDevAttrIntegrated).

    `pageableMemoryAccess` is not enough on its own: discrete cards report it too
    under HMM, and their state vector still has to fit in VRAM.
    """
    return bool(props.get("integrated", 0))


def _meminfo_available(path: str) -> int | None:
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None


def _read_int(path: str) -> int | None:
    """An integer from a cgroup file; None when missing or 'max' (unlimited)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
    except OSError:
        return None
    return None if text == "max" else int(text)


def _cgroup_headroom(self_cgroup: str, mount: str) -> int | None:
    """Bytes this process may still allocate under its cgroup limits, or None if unlimited.

    cgroup v2 walks from the process's group up to the root, since a limit set on a
    parent slice applies too; v1 reads the memory controller's group.
    """
    try:
        with open(self_cgroup, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    best = None
    for line in lines:
        hid, controllers, path = line.split(":", 2)
        if hid == "0" and controllers == "":  # v2
            parts = [p for p in path.split("/") if p]
            for depth in range(len(parts), -1, -1):
                d = os.path.join(mount, *parts[:depth])
                limit = _read_int(os.path.join(d, "memory.max"))
                if limit is None:
                    continue
                used = _read_int(os.path.join(d, "memory.current")) or 0
                best = limit - used if best is None else min(best, limit - used)
        elif "memory" in controllers.split(","):  # v1
            d = os.path.join(mount, "memory", path.lstrip("/"))
            limit = _read_int(os.path.join(d, "memory.limit_in_bytes"))
            if limit is not None and limit < 2**60:  # v1 writes "unlimited" as ~2^63
                used = _read_int(os.path.join(d, "memory.usage_in_bytes")) or 0
                best = limit - used if best is None else min(best, limit - used)
    return None if best is None else max(best, 0)


def available_memory(meminfo: str = "/proc/meminfo", self_cgroup: str = "/proc/self/cgroup",
                     cgroup_mount: str = "/sys/fs/cgroup") -> tuple[int, str]:
    """Memory a new allocation can get, and where the number came from.

    min(MemAvailable, cgroup limit - usage). MemAvailable counts reclaimable page
    cache, which is what a unified-memory GPU can actually use; cudaMemGetInfo
    does not. Falls back to _host_memory where /proc is missing (not Linux).
    """
    host = _meminfo_available(meminfo)
    cg = _cgroup_headroom(self_cgroup, cgroup_mount)
    if host is None:
        host, source = _host_memory()
    else:
        source = "MemAvailable"
    if cg is not None and cg < host:
        return cg, "cgroup limit"
    return host, source


def reserve_bytes(available: int) -> int:
    """Memory left for other processes on a shared machine: QTLESS_RESERVE_GB as given, else
    8 GiB or half of `available`, whichever is less, so a small machine keeps a budget."""
    raw = os.environ.get("QTLESS_RESERVE_GB", "").strip()
    if not raw:
        return min(8 * 2**30, available // 2)
    try:
        gb = float(raw)
    except ValueError:
        raise ValueError(f"QTLESS_RESERVE_GB must be a number of GiB, got {raw!r}") from None
    if gb < 0:
        raise ValueError(f"QTLESS_RESERVE_GB must be >= 0, got {raw!r}")
    return int(gb * 2**30)


def _host_available() -> int:
    return _meminfo_available("/proc/meminfo") or _host_memory()[0]


def _host_budget(name: str, xp, is_gpu: bool, unified: bool) -> Device:
    """A device that allocates from system memory: OS availability minus the reserve, capped by
    the cgroup headroom. The reserve is for the host's other processes, which sit outside a
    container's limit, so it is not taken from the limit too: a 20 GiB container keeps
    its 20 GiB while the host has room. reserve_bytes is what the reserve actually removed."""
    avail, source = available_memory()
    host = _host_available() if source == "cgroup limit" else avail
    budget = min(avail, max(host - reserve_bytes(host), 0))
    return Device(name, xp, budget, is_gpu, unified,
                  budget_source=source, available_bytes=avail, reserve_bytes=avail - budget)


def get_device(spec: str | Device | None = None) -> Device:
    """'auto' (GPU if CuPy works, else CPU; overridable by the QTLESS_DEVICE env var), 'cpu', 'gpu', or a profile name like 'rtx4090'.

    A profile name budgets memory as that GPU would but executes on whatever is
    available, so plans can be checked on a laptop before running on the card.
    """
    if isinstance(spec, Device):
        return spec
    spec = (spec or "auto").lower()
    if spec == "auto":
        spec = os.environ.get("QTLESS_DEVICE", "auto").strip().lower() or "auto"
    if spec in PROFILES_GB:
        real = get_device("auto")
        b = PROFILES_GB[spec] * 2**30
        return Device(f"{spec} (budget)", real.xp, b, real.is_gpu, budget_source="profile",
                      available_bytes=b, live_bytes=real.memory_bytes)
    if spec in ("auto", "gpu"):
        try:
            import cupy as cp  # type: ignore

            free, _total = cp.cuda.runtime.memGetInfo()
            props = cp.cuda.runtime.getDeviceProperties(0)
            name = props["name"].decode()
            if _is_unified(props):
                # memGetInfo leaves out reclaimable page cache on unified memory
                return _host_budget(name, cp, True, True)
            return Device(name, cp, int(free), True, budget_source="cudaMemGetInfo",
                          available_bytes=int(free))
        except Exception:  # noqa: BLE001 - any CuPy failure means no usable GPU
            if spec == "gpu":
                raise RuntimeError("no usable GPU: install cupy-cuda12x (NVIDIA) or cupy-rocm (AMD)")
    return _host_budget("cpu", np, False, False)
