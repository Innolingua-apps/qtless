"""Exact state-vector engine.

Design points aimed at consumer GPUs (16-32 GB, weak FP64):
  * complex64 by default: 2^n * 8 bytes, so 31 qubits fit in 24 GB.
  * In-place gate application ("inplace" engine): amplitudes are gathered and
    scattered in bounded chunks, so peak memory is the state plus a few MB.
    This is the same index arithmetic a CUDA kernel would use; with CuPy it
    runs on the GPU unchanged.
  * Gate fusion: runs of gates on <= max_fuse qubits are merged into one dense
    block, cutting passes over memory (the bottleneck) by several times.
  * Batched execution: bind a parameter to an array of B values and all B
    circuits run in one pass, which keeps a GPU busy on small circuits.
  * Adjoint differentiation: exact gradients of <O> for all parameters at the
    cost of ~3 circuit evaluations.
  * Diagonal runs (diagonal.py): consecutive diagonal gates (a QAOA cost layer) are one
    phase multiply, and a Z-only observable one diagonal, forward and in the gradient.
"""
from __future__ import annotations

import functools
from collections.abc import Mapping

import numpy as np

from .backends import make_backend
from .circuit import Circuit, Op, Param
from .device import Device, get_device
from .diagonal import Run, as_rz, observable_diagonal, runs
from .jobs import checkpoint
from .pauli import PauliSum


# ---------------------------------------------------------------------------
# Gate fusion
# ---------------------------------------------------------------------------
def embed(M: np.ndarray, gate_qubits: tuple[int, ...], block: tuple[int, ...]) -> np.ndarray:
    """Expand a gate matrix (..., 2^k, 2^k) onto the sorted qubit tuple `block`."""
    k, m = len(gate_qubits), len(block)
    if tuple(gate_qubits) == tuple(block):
        return M
    rest = [q for q in block if q not in gate_qubits]
    batch = M.shape[:-2]
    dr = 1 << (m - k)
    full = M[..., :, None, :, None] * np.eye(dr, dtype=M.dtype)[:, None, :]
    order = list(gate_qubits) + rest  # current axis order (rows, then cols)
    full = full.reshape(batch + (2,) * (2 * m))
    nb = len(batch)
    perm = list(range(nb))
    perm += [nb + order.index(q) for q in block]
    perm += [nb + m + order.index(q) for q in block]
    return full.transpose(perm).reshape(batch + (1 << m, 1 << m))


def fuse(ops: list[Op], max_fuse: int, binding: Mapping | None = None) -> list[tuple[tuple[int, ...], np.ndarray]]:
    """Greedy fusion into blocks of at most max_fuse qubits. Returns [(qubits, matrix)]."""
    out: list[tuple[tuple[int, ...], np.ndarray]] = []
    open_blocks: dict[int, list] = {}  # qubit -> block (shared list object): [set, [ops]]

    def emit(block):
        qs = tuple(sorted(block[0]))
        U = None
        for op in block[1]:
            G = embed(op.matrix(binding), op.qubits, qs)
            U = G if U is None else G @ U
        out.append((qs, U))
        for q in qs:
            open_blocks.pop(q, None)

    for op in ops:
        touched = []
        for q in op.qubits:
            b = open_blocks.get(q)
            if b is not None and all(b is not t for t in touched):
                touched.append(b)
        union = set(op.qubits).union(*[b[0] for b in touched])
        if len(union) <= max(max_fuse, len(op.qubits)):
            block = [union, [o for b in touched for o in b[1]] + [op]]
        else:
            for b in touched:
                emit(b)
            block = [set(op.qubits), [op]]
        for q in block[0]:
            open_blocks[q] = block
    seen = []
    for b in open_blocks.values():
        if all(b is not s for s in seen):
            seen.append(b)
    for b in seen:
        emit(b)
    return out


def _masks(ps: dict[int, str], n: int) -> tuple[int, int, int]:
    xm = zm = ny = 0
    for q, p in ps.items():
        bit = 1 << (n - 1 - q)
        if p in "XY":
            xm |= bit
        if p in "ZY":
            zm |= bit
        ny += p == "Y"
    return xm, zm, ny


@functools.cache
def custatevec_usable() -> bool:
    """cuStateVec is importable and the GPU is NVIDIA (not ROCm)."""
    try:
        import cupy
        from cuquantum.bindings import custatevec  # noqa: F401
    except ImportError:
        return False
    return not cupy.cuda.runtime.is_hip


def default_engine(device: Device, num_qubits: int, dtype=np.complex64, batch: int | None = None) -> str:
    """The engine "auto" resolves to: cuStateVec on NVIDIA, else the CuPy/NumPy kernels.
    Reshape is faster (42 vs 24 GB/s on the GB10) but holds a second copy of the state, so
    in-place is only the fallback for when that copy does not fit."""
    if device.is_gpu and custatevec_usable():
        return "custatevec"
    need = 2 * (1 << num_qubits) * np.dtype(dtype).itemsize * (batch or 1)
    return "reshape" if need < device.memory_bytes * 0.5 else "inplace"


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------
class StateVector:
    def __init__(self, num_qubits: int, device: str | Device | None = None, dtype=np.complex64,
                 engine: str = "auto", max_fuse: int | None = None, batch: int | None = None,
                 diagonal: bool = True):
        self.n = num_qubits
        self.diagonal = diagonal  # False: gate by gate (the reference path for tests)
        self.device = get_device(device)
        self.xp = self.device.xp
        self.dtype = np.dtype(dtype)
        if engine == "auto":
            engine = default_engine(self.device, num_qubits, self.dtype, batch)
        self.engine = engine
        # widths from bench/experiments/fusion_sweep.py: 5 beats 4 by 16-25% on cuStateVec
        default_fuse = 5 if engine == "custatevec" else (4 if self.device.is_gpu else 3)
        self.max_fuse = max_fuse if max_fuse is not None else default_fuse
        self.batch = batch
        need = (1 << num_qubits) * self.dtype.itemsize * (batch or 1)
        if need > self.device.memory_bytes:
            raise MemoryError(f"{num_qubits}-qubit state needs {need / 2**30:.1f} GiB, "
                              f"{self.device.name} has {self.device.memory_bytes / 2**30:.1f} GiB; "
                              "use qtless.simulate() to pick a method that fits")
        self.diagonal_budget = self.device.memory_bytes / 8  # bytes of kept S/C arrays per run
        self._cache: dict = {}
        self._real = np.finfo(self.dtype).dtype  # precision of the kept diagonal arrays
        self.reset()
        self.backend = make_backend("batched" if batch and engine != "custatevec" else engine, self.xp)

    def reset(self):
        xp = self.xp
        shape = (self.batch, 1 << self.n) if self.batch else (1 << self.n,)
        self.psi = xp.zeros(shape, dtype=self.dtype)
        self.psi[..., 0] = 1
        return self

    def apply_matrix(self, M: np.ndarray, targets: tuple[int, ...]):
        M = np.asarray(M, dtype=self.dtype)
        if M.ndim == 3 and not self.batch:
            raise ValueError("batched parameters need StateVector(batch=B)")
        self.psi = self.backend.apply(self.psi, M, targets, self.n)
        return self

    def _cached(self, key, make):
        if key not in self._cache:
            if len(self._cache) >= 64:
                self._cache.clear()
            self._cache[key] = make()
        return self._cache[key]

    def _segments(self, circuit: Circuit, x_runs: bool = False):
        """[("ops", ops) | ("diag", Run) | ("xdiag", (H blocks, Run))] for the circuit's gates
        (cached per gate list); x_runs (the adjoint pass) turns runs of rx into H, diagonal, H."""
        def segment(kind, ops):
            if kind == "diag":
                return kind, self._cached(("run", ops), lambda: Run(ops, self.n, self.xp, self._real))
            if kind == "xdiag":
                h = fuse([Op("h", (q,)) for q in sorted({op.qubits[0] for op in ops})], self.max_fuse)
                return kind, (h, self._cached(("run", as_rz(ops)), lambda: Run(as_rz(ops), self.n, self.xp, self._real)))
            return kind, ops

        return self._cached(("segments", tuple(circuit.ops), self.diagonal_budget, x_runs), lambda: [
            segment(kind, ops) for kind, ops in runs(circuit.ops, self.n, self.diagonal_budget, x_runs)])

    def _apply_to(self, arr, M, targets):
        return self.backend.apply(arr, np.asarray(M, dtype=self.dtype), targets, self.n)

    def _diagonal_of(self, obs: PauliSum):
        if not self.diagonal or len(obs.terms) < 2:
            return None
        key = ("obs", tuple((c, tuple(sorted(ps.items()))) for c, ps in obs.terms))
        return self._cached(key, lambda: observable_diagonal(obs, self.n, self.xp, self._real))

    def run(self, circuit: Circuit, binding: Mapping | None = None, fuse_gates: bool = True):
        if circuit.num_qubits != self.n:
            raise ValueError("qubit count mismatch")
        if self.diagonal and fuse_gates:  # a diagonal run is a fusion too; fuse_gates=False is gate by gate
            units = []
            for kind, seg in self._segments(circuit):
                if kind == "diag":
                    units.append(seg)
                elif self.max_fuse > 1:
                    units += fuse(list(seg), self.max_fuse, binding)
                else:
                    units += [(op.qubits, op.matrix(binding)) for op in seg]
            for i, u in enumerate(units):
                checkpoint(i, len(units))
                if isinstance(u, Run):
                    self.psi = self.psi * u.phase(binding, self.dtype)
                else:
                    self.apply_matrix(u[1], u[0])
            checkpoint(len(units), len(units))
            return self
        if fuse_gates and self.max_fuse > 1:
            blocks = fuse(circuit.ops, self.max_fuse, binding)
            for i, (qs, U) in enumerate(blocks):
                checkpoint(i, len(blocks))
                self.apply_matrix(U, qs)
            checkpoint(len(blocks), len(blocks))
        else:
            for i, op in enumerate(circuit.ops):
                checkpoint(i, len(circuit.ops))
                self.apply_matrix(op.matrix(binding), op.qubits)
            checkpoint(len(circuit.ops), len(circuit.ops))
        return self

    # -- readout ---------------------------------------------------------------
    def expectation(self, obs) -> np.ndarray | float:
        obs = PauliSum.parse(obs)
        D = self._diagonal_of(obs)
        if D is not None:
            xp = self.xp
            val = self.device.to_host(xp.sum(D * xp.abs(self.psi) ** 2, axis=-1))
            return float(val) if np.ndim(val) == 0 else val
        total = 0
        for c, ps in obs.terms:
            xm, zm, ny = _masks(ps, self.n)
            total = total + c * self.backend.expect_pauli(self.psi, xm, zm, ny, self.n)
        val = self.device.to_host(self.xp.real(self.xp.asarray(total)))
        return float(val) if np.ndim(val) == 0 else val

    def probabilities(self) -> np.ndarray:
        return self.device.to_host(self.backend.probabilities(self.psi))

    def marginal(self, qubits) -> np.ndarray:
        """Probabilities of the given qubits (first listed = most significant bit)."""
        if self.batch:
            raise ValueError("marginal() on a batched state: index a single row first")
        return self.backend.marginal_probabilities(self.psi, list(qubits), self.n)

    def amplitude(self, bitstring: str) -> complex:
        return complex(self.device.to_host(self.psi[..., int(bitstring, 2)]))

    def sample(self, shots: int, seed: int | None = None) -> dict[str, int]:
        if self.batch:
            raise ValueError("sample() on a batched state: index a single row first")
        idx = self.backend.sample_indices(self.psi, shots, seed)
        vals, cnt = np.unique(np.minimum(idx, (1 << self.n) - 1), return_counts=True)
        return {format(int(v), f"0{self.n}b"): int(c) for v, c in zip(vals, cnt)}

    def statevector(self) -> np.ndarray:
        return self.device.to_host(self.psi)

    # -- gradients ---------------------------------------------------------------
    def gradient(self, circuit: Circuit, obs, binding: Mapping) -> tuple[np.ndarray | float, dict[str, np.ndarray | float]]:
        """Adjoint differentiation: returns (<O>, {param: d<O>/dparam})."""
        obs = PauliSum.parse(obs)
        self.reset().run(circuit, binding, fuse_gates=True)
        value = self.expectation(obs)
        # lam = O |psi>
        psi = self.psi
        D = self._diagonal_of(obs)
        if D is not None:
            lam = D * psi
        else:
            lam = self.xp.zeros_like(psi)
            for c, ps in obs.terms:
                tmp = psi.copy()
                self.psi = tmp
                for q, p in ps.items():
                    self.apply_matrix(_PMAT[p], (q,))
                lam = lam + c * self.psi
            self.psi = psi
        grads: dict[str, object] = {name: 0.0 for name in circuit.parameters}
        segments = self._segments(circuit, x_runs=True) if self.diagonal else [("ops", circuit.ops)]
        # stop after the first parametrised gate: undoing the gates before it (the initial H layer)
        # changes no gradient, so psi is left there, not back at |0>
        todo = sum(bool((seg[1] if kind == "xdiag" else seg).S) if kind != "ops" else
                   sum(op.is_symbolic for op in seg) for kind, seg in segments)
        for kind, seg in reversed(segments):
            if not todo:
                break
            if kind in ("diag", "xdiag"):
                h, run = seg if kind == "xdiag" else ((), seg)
                for qs, U in h:  # into the basis where the run is diagonal (H is its own inverse)
                    self.psi, lam = self._apply_to(self.psi, U, qs), self._apply_to(lam, U, qs)
                for name, g in run.gradients(lam, self.psi).items():
                    grads[name] = grads[name] + self.device.to_host(g)
                back = self.xp.conj(run.phase(binding, self.dtype))
                self.psi = self.psi * back
                lam = lam * back
                for qs, U in h:
                    self.psi, lam = self._apply_to(self.psi, U, qs), self._apply_to(lam, U, qs)
                todo -= bool(run.S)
                continue
            for op in reversed(seg):
                if not todo:
                    break
                lam = self._back(op, binding, lam, grads)
                todo -= op.is_symbolic
        grads = {k: (float(v) if np.ndim(v) == 0 else v) for k, v in grads.items()}
        return value, grads

    def _back(self, op, binding, lam, grads):
        """One gate of the adjoint pass: psi <- G^dag psi, the gate's gradient term, lam <- G^dag lam."""
        Ud = np.conj(np.swapaxes(op.matrix(binding), -1, -2))
        self.apply_matrix(Ud, op.qubits)  # psi <- G^dag psi
        if op.is_symbolic:
            if op.gate.dmatrix is None or len(op.params) != 1:
                raise NotImplementedError(f"gradient through symbolic {op.name}")
            p: Param = op.params[0]
            phi = self.psi
            self.psi = phi.copy()
            self.apply_matrix(op.dmatrix(binding), op.qubits)
            mu = self.psi
            self.psi = phi
            g = 2 * self.xp.real(self.xp.sum(self.xp.conj(lam) * mu, axis=-1)) * p.scale
            grads[p.name] = grads[p.name] + self.device.to_host(g)
        psi_now = self.psi
        self.psi = lam
        self.apply_matrix(Ud, op.qubits)
        lam = self.psi
        self.psi = psi_now
        return lam


_PMAT = {
    "X": np.array([[0, 1], [1, 0]], dtype=complex),
    "Y": np.array([[0, -1j], [1j, 0]], dtype=complex),
    "Z": np.array([[1, 0], [0, -1]], dtype=complex),
}
