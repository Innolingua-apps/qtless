"""GPU self-check: python -m qtless.doctor [--max-qubits N]

Reports the platform, checks that GPU results match the CPU reference, and
measures how close the state-vector kernels get to memory bandwidth.
"""
from __future__ import annotations

import argparse
import platform
import re
import sys
import time

import numpy as np

from .circuit import random_circuit
from .device import get_device
from .planner import budget_text
from .statevector import StateVector


def _sync(dev):
    if dev.is_gpu:
        dev.xp.cuda.Stream.null.synchronize()


def _cuda_ver(v: int) -> str:
    return f"{v // 1000}.{(v % 1000) // 10}"


def _nvidia_driver() -> str:
    try:
        with open("/proc/driver/nvidia/version", encoding="utf-8") as f:
            line = f.readline()
            match = re.search(r"\b\d+\.\d+(\.\d+)?\b", line)
            if match:
                return match.group(0)
    except OSError:
        pass
    return "unknown"


def report(dev) -> list[str]:
    lines = [
        f"python   {sys.version.split()[0]} on {platform.machine()} ({platform.system()})",
        f"numpy    {np.__version__}",
    ]
    try:
        import cupy as cp  # type: ignore

        lines.append(f"cupy     {cp.__version__}")
        props = cp.cuda.runtime.getDeviceProperties(0)
        lines.append(
            f"gpu      {props['name'].decode()}, compute capability {props['major']}.{props['minor']}, "
            f"{props['multiProcessorCount']} SMs"
        )
        api, rt = cp.cuda.runtime.driverGetVersion(), cp.cuda.runtime.runtimeGetVersion()
        lines.append(f"cuda     driver {_nvidia_driver()}, CUDA driver API {_cuda_ver(api)}, "
                     f"runtime {_cuda_ver(rt)}")
    except Exception as e:  # noqa: BLE001
        lines.append(f"cupy     not usable ({type(e).__name__}: {e})")
        lines.append("         install the CuPy wheel matching your CUDA major version, e.g. pip install cupy-cuda12x / cupy-cuda13x")

    backends = []
    try:
        from cuquantum.bindings import custatevec  # type: ignore

        v = custatevec.get_version()
        backends.append(f"cuStateVec {v // 10000}.{(v // 100) % 100}.{v % 100}")
    except Exception:  # noqa: BLE001, S110
        pass
    try:
        import cupy  # type: ignore  # noqa: F401

        backends.append("CuPy")
    except Exception:  # noqa: BLE001, S110
        pass
    backends.append("NumPy")
    lines.append(f"backends {', '.join(backends)}")

    if dev.unified:
        kind = "unified (GPU allocates from system memory)"
    elif dev.is_gpu:
        kind = "discrete GPU memory"
    else:
        kind = "host memory (CPU)"
    lines.append(f"memory   {kind}")

    lines.append(f"budget   {budget_text(dev)}")
    n64 = dev.max_statevector_qubits(np.complex64)
    n128 = dev.max_statevector_qubits(np.complex128)
    lines.append(f"limit    {n64} qubits complex64, {n128} qubits complex128 (exact state vector)")

    return lines


CPU_DEFAULT_QUBITS = 22
SLOW_RUN_S = 10.0  # stop the table once one size takes longer than this


def default_top(dev) -> int:
    """Largest size timed when --max-qubits is not given."""
    return min(dev.max_statevector_qubits() - 1, 30 if dev.is_gpu else CPU_DEFAULT_QUBITS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m qtless.doctor")
    ap.add_argument("--max-qubits", type=int, default=None, help="largest state-vector size to time")
    args = ap.parse_args(argv)

    dev = get_device("auto")
    for line in report(dev):
        print(line)
    print(f"device   {dev.name}, {dev.memory_bytes / 2**30:.1f} GiB free, "
          f"state-vector limit {dev.max_statevector_qubits()} qubits (complex64)")

    # 1. correctness against a CPU double-precision reference
    n = 16
    c = random_circuit(n, 12, seed=7)
    ref = StateVector(n, "cpu", dtype=np.complex128).run(c).statevector()
    ok = True
    for engine in ("inplace", "reshape"):
        got = StateVector(n, dev, engine=engine).run(c).statevector()
        ov = abs(np.vdot(ref, got))
        good = ov > 1 - 1e-4
        ok &= good
        print(f"check    {engine:<8} engine on {dev.name}: overlap with CPU reference {ov:.6f} {'OK' if good else 'FAIL'}")

    # 2. throughput: fused 4-qubit blocks, effective bandwidth
    top = args.max_qubits or default_top(dev)
    print(f"\n{'qubits':>6} {'blocks':>6} {'s/run':>8} {'GB/s eff.':>10}")
    for n in range(20, top + 1, 2):
        c = random_circuit(n, 10, seed=n)
        sv = StateVector(n, dev, engine="inplace", max_fuse=4)
        from .statevector import fuse

        nblocks = len(fuse(c.ops, 4))
        sv.run(c)  # warm-up (kernel compilation)
        _sync(dev)
        t = time.perf_counter()
        sv.reset().run(c)
        _sync(dev)
        dt = time.perf_counter() - t
        traffic = nblocks * 2 * (2**n) * 8  # read + write the state per block
        print(f"{n:>6} {nblocks:>6} {dt:>8.3f} {traffic / dt / 1e9:>10.1f}")
        if dt > SLOW_RUN_S and n < top:
            print(f"(stopped after {n} qubits: one run took over {SLOW_RUN_S:.0f} s; "
                  f"pass --max-qubits {top} to time the rest)")
            break
    if args.max_qubits is None:
        print(f"(default table ends at {top} qubits; pass --max-qubits N for larger sizes)")
    print("\nall checks passed" if ok else "\nSOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
