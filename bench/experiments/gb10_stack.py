"""Stack measurements on the dev server (NVIDIA GB10). Run: .venv/bin/python bench/experiments/gb10_stack.py

Measures what qtless's stack choices (own CuPy kernels, cuStateVec, no PyTorch) depend on:
  1. memory bandwidth (GPU and CPU) and FP32 vs FP64 throughput,
  2. one fused 2-qubit gate on a 28-qubit state: qtless kernels vs CuPy vs PyTorch vs cuStateVec,
  3. full random circuits: qtless (GPU) vs cuStateVec vs Qiskit Aer (CPU), with overlap checks,
  4. VQE-style adjoint gradient: inplace vs custatevec engine.
Sizes stay <= 30 qubits (8 GiB complex64) because the machine's memory is shared;
--big instead runs only the 32-qubit (32 GiB) exact runs through simulate().
"""
from __future__ import annotations

import sys
import time

import numpy as np

sys.path.insert(0, __file__.rsplit("/bench/", 1)[0])
import cupy as cp  # noqa: E402

import qtless as ql  # noqa: E402

sys.path.insert(0, __file__.rsplit("/bench/", 1)[0] + "/tests")
from oracle import to_qiskit  # noqa: E402

from qtless.backends import apply_inplace, apply_reshape
from qtless.statevector import fuse  # noqa: E402

DEV = ql.get_device("gb10")  # fixed full-machine budget, independent of what else is running


def gtime(f, repeat=3):
    best = float("inf")
    for _ in range(repeat):
        cp.cuda.Device().synchronize()
        t = time.perf_counter()
        f()
        cp.cuda.Device().synchronize()
        best = min(best, time.perf_counter() - t)
    return best


def hardware():
    print("== 1. hardware ==")
    a = cp.ones(2**30, dtype=cp.float32)  # 4 GiB
    b = cp.empty_like(a)
    t = gtime(lambda: cp.copyto(b, a))
    print(f"GPU copy bandwidth      {2 * a.nbytes / t / 1e9:7.1f} GB/s")
    del a, b
    h = np.ones(2**29, dtype=np.float32)  # 2 GiB
    g = np.zeros_like(h)  # touched, so page faults are not timed
    t = float("inf")
    for _ in range(3):
        t0 = time.perf_counter(); np.copyto(g, h); t = min(t, time.perf_counter() - t0)
    print(f"CPU copy (1 thread)     {2 * h.nbytes / t / 1e9:7.1f} GB/s")
    del h, g
    for dt in (cp.float32, cp.float64, cp.complex64, cp.complex128):
        m = 8192 if dt in (cp.float32, cp.float64) else 4096
        x = cp.random.random((m, m)).astype(dt)
        t = gtime(lambda: x @ x)
        flops = 2 * m**3 * (4 if cp.dtype(dt).kind == "c" else 1)
        print(f"GPU matmul {cp.dtype(dt).name:<11} {flops / t / 1e12:7.2f} TFLOP/s")
        del x


def custatevec_ctx():
    import cuquantum
    from cuquantum.bindings import custatevec as cusv

    h = cusv.create()
    C32 = cuquantum.cudaDataType.CUDA_C_32F

    def apply(sv, n, M, qubits):
        # qtless is big-endian with qubit 0 most significant; cuStateVec targets are bit
        # indices and its matrix index takes targets[0] as the least significant bit.
        targets = [n - 1 - q for q in reversed(qubits)]
        M = np.ascontiguousarray(M, dtype=np.complex64)
        ws = cusv.apply_matrix_get_workspace_size(
            h, C32, n, M.ctypes.data, C32, cusv.MatrixLayout.ROW, 0, len(targets), 0,
            cusv.ComputeType.COMPUTE_32F)
        buf = cp.empty(ws, dtype=cp.uint8) if ws else None
        cusv.apply_matrix(h, sv.data.ptr, C32, n, M.ctypes.data, C32, cusv.MatrixLayout.ROW, 0,
                          targets, len(targets), [], [], 0, cusv.ComputeType.COMPUTE_32F,
                          buf.data.ptr if ws else 0, ws)

    return apply


def torch_time(M, qs, n):
    """PyTorch tensordot for the same gate, or None when torch is not installed.

    PyTorch was measured once and rejected (no faster than CuPy, ~3 GB of wheels); it is no longer in
    the environment, so this row only runs where someone installs torch by hand.
    """
    try:
        import torch
    except ImportError:
        return None
    tp = torch.zeros(1 << n, dtype=torch.complex64, device="cuda")
    Mt = torch.as_tensor(M, device="cuda").reshape(2, 2, 2, 2)

    def torch_apply():
        T = tp.reshape((2,) * n)
        out = torch.tensordot(Mt, T, dims=([2, 3], list(qs)))
        torch.movedim(out, [0, 1], list(qs)).contiguous()
        torch.cuda.synchronize()

    return gtime(torch_apply)


def one_gate(cusv_apply):
    n = 28
    print(f"\n== 2. one random 2-qubit gate, {n} qubits complex64 (2 GiB), targets (3, 17) ==")
    rng = np.random.default_rng(0)
    M = np.linalg.qr(rng.normal(size=(4, 4)) + 1j * rng.normal(size=(4, 4)))[0].astype(np.complex64)
    qs = (3, 17)
    psi = cp.zeros(1 << n, dtype=cp.complex64); psi[0] = 1
    bytes_rw = 2 * psi.nbytes
    rows = []
    rows.append(("qtless inplace (gather)", gtime(lambda: apply_inplace(psi, M, qs, n, cp))))
    rows.append(("qtless reshape (CuPy tensordot)", gtime(lambda: apply_reshape(psi, M, qs, n, cp))))
    rows.append(("cuStateVec apply_matrix", gtime(lambda: cusv_apply(psi, n, M, qs))))
    del psi
    rows.append(("PyTorch tensordot", torch_time(M, qs, n)))
    for name, t in rows:
        if t is None:
            print(f"{name:<34} skipped (torch not installed)")
            continue
        print(f"{name:<34} {t * 1e3:8.2f} ms   {bytes_rw / t / 1e9:6.1f} GB/s effective")


def circuits(cusv_apply):
    # Aer runs in this process: its libgomp only clashed with PyTorch's.
    from qiskit import transpile
    from qiskit_aer import AerSimulator

    aer = AerSimulator(method="statevector", precision="single")
    print("\n== 3. random circuits, depth 20 (u3 + brickwork cz), complex64 ==")
    print(f"{'n':>3} {'gates':>6} {'qtless inplace':>15} {'qtless reshape':>15} {'cuSV unfused':>13} "
          f"{'cuSV fused4':>12} {'Aer CPU':>9} {'ov cuSV':>8} {'ov Aer':>8}")
    for n in (20, 24, 26, 28, 30):
        c = ql.random_circuit(n, 20, seed=n)
        t_ip = gtime(lambda: ql.StateVector(n, DEV, engine="inplace", max_fuse=4).run(c), repeat=1)
        t_rs = gtime(lambda: ql.StateVector(n, DEV, engine="reshape", max_fuse=4).run(c), repeat=1) \
            if n <= 28 else float("nan")
        sv = ql.StateVector(n, DEV, engine="inplace", max_fuse=4).run(c)

        def cusv_run(fused):
            psi = cp.zeros(1 << n, dtype=cp.complex64); psi[0] = 1
            ops = fuse(c.ops, 4) if fused else [(op.qubits, op.matrix()) for op in c.ops]
            for qs, U in ops:
                cusv_apply(psi, n, U, qs)
            return psi

        t_cu = gtime(lambda: cusv_run(False), repeat=1)
        t_cf = gtime(lambda: cusv_run(True), repeat=1)
        ov = abs(complex(cp.vdot(cusv_run(True), sv.psi)))  # cuStateVec vs qtless
        t_aer, ov_aer = float("nan"), float("nan")
        if n <= 28:
            qc = transpile(to_qiskit(c), aer, optimization_level=0)
            qc.save_statevector()
            t0 = time.perf_counter()
            r = aer.run(qc).result()
            t_aer = time.perf_counter() - t0
            if n <= 24:
                ov_aer = abs(np.vdot(np.asarray(r.get_statevector()), sv.statevector()))
            del r
        print(f"{n:>3} {len(c):>6} {t_ip:>14.3f}s {t_rs:>14.3f}s {t_cu:>12.3f}s {t_cf:>11.3f}s "
              f"{t_aer:>8.2f}s {ov:>8.5f} {ov_aer:>8.5f}")
        del sv
        cp.get_default_memory_pool().free_all_blocks()


def vqe_gradient():
    n, layers = 24, 4
    print(f"\n== 4. VQE gradient, {n} qubits, {layers} layers (ry + cz brickwork), Z0 Z1 + X5 ==")
    c = ql.Circuit(n)
    binding = {}
    rng = np.random.default_rng(0)
    for layer in range(layers):
        for q in range(n):
            p = ql.Param(f"t{layer}_{q}")
            binding[p.name] = float(rng.uniform(0, 2 * np.pi))
            c.ry(p, q)
        for q in range(layer % 2, n - 1, 2):
            c.cz(q, q + 1)
    obs = "Z0 Z1 + X5"
    res = {}
    for eng in ("inplace", "custatevec"):
        def run():
            return ql.StateVector(n, DEV, engine=eng, max_fuse=4).gradient(c, obs, binding)

        res[eng] = run()  # warm-up
        t = gtime(run, repeat=1)
        print(f"{eng:<12} {t:8.3f} s   value {res[eng][0]:.6f}")
        cp.get_default_memory_pool().free_all_blocks()
    diff = max(abs(res["inplace"][1][k] - res["custatevec"][1][k]) for k in binding)
    print(f"max |grad difference| inplace vs custatevec: {diff:.2e}")


def big(n=32):
    """--big: exact runs at n qubits through simulate(), with the live device budget."""
    import threading
    import urllib.request

    from qtless.device import available_memory
    from qtless.examples import qft

    dev = ql.get_device("gpu")
    print(f"\n== big: {n} qubits through simulate(), live budget ==")
    print(f"budget {dev.budget_source}: {dev.memory_bytes / 2**30:.1f} GiB, "
          f"limit {dev.max_statevector_qubits()} qubits (complex64)")
    print(f"{'circuit':<12} {'gates':>6} {'method':>12} {'engine':>11} {'s':>7} {'pool GiB':>9} "
          f"{'min avail GiB':>14} {'<Z0>':>9}")
    for name, c in (("random d20", ql.random_circuit(n, 20, seed=n)), ("qft", qft(n))):
        low = [available_memory()[0]]
        done = threading.Event()

        def watch():
            while not done.wait(0.2):
                low[0] = min(low[0], available_memory()[0])

        th = threading.Thread(target=watch)
        th.start()
        t0 = time.perf_counter()
        r = ql.simulate(c, "Z0", device=dev)
        dt = time.perf_counter() - t0
        done.set()
        th.join()
        pool = cp.get_default_memory_pool().total_bytes()
        engine = r.plan.details.get("engine", "-").split(",")[0]
        print(f"{name:<12} {len(c):>6} {r.plan.method:>12} {engine:>11} {dt:>7.2f} {pool / 2**30:>9.2f} "
              f"{low[0] / 2**30:>14.1f} {float(r.expectation):>9.5f}")
        del r
        cp.get_default_memory_pool().free_all_blocks()
    try:  # a co-tenant on this machine: the local Ollama server, if there is one
        urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5).read()
        print("co-tenant check: Ollama still answers")
    except OSError as e:
        print(f"co-tenant check: Ollama not reachable ({e})")


if __name__ == "__main__":
    if "--big" in sys.argv:
        big()
        raise SystemExit
    hardware()
    apply = custatevec_ctx()
    one_gate(apply)
    circuits(apply)
    vqe_gradient()
