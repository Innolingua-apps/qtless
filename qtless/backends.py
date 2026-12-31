"""Backend implementations for quantum state-vector simulation.

Internal: not part of the public surface (see qtless/__init__.py); it may change between versions.
"""

from __future__ import annotations

import numpy as np

CHUNK = 1 << 20  # amplitude groups per gather/scatter pass


def _parity(v):
    v = v.copy()
    for s in (32, 16, 8, 4, 2, 1):
        v ^= v >> s
    return v & 1


def apply_inplace(psi, M, targets: tuple[int, ...], n: int, xp, chunk: int | None = None):
    """psi (2^n,) flat; M (d, d). Applies M to `targets` in place, chunk by chunk (CHUNK groups
    unless `chunk` says)."""
    chunk = chunk or CHUNK
    k = len(targets)
    d = 1 << k
    pos = [n - 1 - t for t in targets]
    offs = np.zeros(d, dtype=np.int64)
    for l in range(d):
        for j in range(k):
            if (l >> (k - 1 - j)) & 1:
                offs[l] |= 1 << pos[j]
    offs = xp.asarray(offs)
    Mt = xp.asarray(M.T)
    sorted_pos = sorted(pos)
    G = 1 << (n - k)
    for start in range(0, G, chunk):
        g = xp.arange(start, min(start + chunk, G), dtype=xp.int64)
        for p in sorted_pos:
            g = ((g >> p) << (p + 1)) | (g & ((1 << p) - 1))
        idx = g[:, None] + offs[None, :]
        psi[idx] = psi[idx] @ Mt
    return psi


def apply_reshape(psi, M, targets: tuple[int, ...], n: int, xp):
    """psi (2^n,) flat. Fast on CPU but allocates one temporary copy of the state."""
    k = len(targets)
    T = psi.reshape((2,) * n)
    Mt = xp.asarray(M).reshape((2,) * (2 * k))
    out = xp.tensordot(Mt, T, axes=(list(range(k, 2 * k)), list(targets)))
    out = xp.moveaxis(out, list(range(k)), list(targets))
    return xp.ascontiguousarray(out).reshape(-1)


def apply_batched(psi, M, targets: tuple[int, ...], n: int, xp):
    """psi (B, 2^n); M (d, d) or (B, d, d)."""
    k = len(targets)
    B = psi.shape[0]
    T = psi.reshape((B,) + (2,) * n)
    src = [1 + t for t in targets]
    dst = list(range(n + 1 - k, n + 1))
    T = xp.moveaxis(T, src, dst)
    shp = T.shape
    T = T.reshape(B, -1, 1 << k) @ xp.swapaxes(xp.asarray(M), -1, -2)
    T = xp.moveaxis(T.reshape(shp), dst, src)
    return xp.ascontiguousarray(T).reshape(B, -1)


def pauli_apply_phase(psi, xmask: int, zmask: int, ny: int, n: int, xp, chunk: int | None = None):
    """Returns <psi|P|psi> (per batch row if psi is 2-D) for P given by masks, chunked."""
    chunk = chunk or CHUNK
    N = 1 << n
    total = 0
    for start in range(0, N, chunk):
        i = xp.arange(start, min(start + chunk, N), dtype=xp.int64)
        sgn = 1 - 2 * _parity(i & zmask)
        a = psi[..., i]
        b = psi[..., i ^ xmask]
        total = total + xp.sum(xp.conj(b) * a * sgn, axis=-1)
    return total * (1j**ny)


class Backend:
    """Base class for quantum state-vector backends."""

    name: str = "base"

    def __init__(self, xp):
        self.xp = xp

    def apply(self, psi, M, targets, n):
        """Apply a matrix to the state vector.

        Args:
            psi: State vector
            M: Matrix to apply
            targets: Target qubits
            n: Number of qubits

        Returns:
            Updated state vector
        """
        raise NotImplementedError

    def expect_pauli(self, psi, xmask, zmask, ny, n):
        """Compute expectation value of a Pauli string."""
        return pauli_apply_phase(psi, xmask, zmask, ny, n, self.xp)

    def probabilities(self, psi):
        """Return the probability distribution."""
        return self.xp.abs(psi) ** 2

    def marginal_probabilities(self, psi, qubits, n):
        """Host array of length 2**len(qubits); first qubit in `qubits` is the most significant bit."""
        qubits = [int(q) for q in qubits]
        p = (self.xp.abs(psi) ** 2).reshape((2,) * n)
        rest = tuple(a for a in range(n) if a not in qubits)
        m = p.sum(axis=rest)
        m = self.xp.transpose(m, [int(i) for i in np.argsort(np.argsort(qubits))])
        m = self.xp.ascontiguousarray(m).reshape(-1)
        return m.get() if hasattr(m, "get") else np.asarray(m)

    def sample_indices(self, psi, shots, seed):
        """Sample indices from the state vector."""
        p = self.xp.abs(psi) ** 2
        cdf = self.xp.cumsum(p.astype(self.xp.float64))
        r = self.xp.asarray(np.random.default_rng(seed).random(shots) * float(cdf[-1]))
        idx = self.xp.searchsorted(cdf, r)

        # Convert to host array
        if hasattr(idx, 'get'):
            idx = idx.get()
        else:
            idx = np.asarray(idx)

        return np.minimum(idx, psi.shape[-1] - 1)


class InplaceBackend(Backend):
    """In-place application backend."""

    name: str = "inplace"

    def apply(self, psi, M, targets, n):
        """Apply matrix in place."""
        return apply_inplace(psi, M, targets, n, self.xp)


class ReshapeBackend(Backend):
    """Reshape-based application backend."""

    name: str = "reshape"

    def apply(self, psi, M, targets, n):
        """Apply matrix using reshape operations."""
        return apply_reshape(psi, M, targets, n, self.xp)


class BatchedBackend(Backend):
    """Batched execution backend."""

    name: str = "batched"

    def apply(self, psi, M, targets, n):
        """Apply matrix in batched mode."""
        return apply_batched(psi, M, targets, n, self.xp)


class CustatevecBackend(Backend):
    """CuStateVec backend for GPU-accelerated quantum simulation."""

    name: str = "custatevec"
    _handle = None

    def __init__(self, xp):
        super().__init__(xp)
        try:
            import cupy  # noqa: F401
            from cuquantum.bindings import custatevec
        except ImportError as e:
            raise RuntimeError("custatevec backend needs CuPy and cuQuantum: install the 'gpu' extra") from e
        self._cusv = custatevec
        self._handle = None
        self._ws = None
        self._ws_size = 0

    def _dt(self, psi):
        """Create the cuStateVec handle on first use and return psi's CUDA data type.

        Args:
            psi: State vector (cupy array), complex64 or complex128.

        Returns:
            The matching ``cudaDataType`` member.

        Raises:
            ValueError: If psi has any other dtype.
        """
        from cuquantum import cudaDataType

        if self._handle is None:
            self._handle = self._cusv.create()
        if psi.dtype == np.complex64:
            return cudaDataType.CUDA_C_32F
        if psi.dtype == np.complex128:
            return cudaDataType.CUDA_C_64F
        raise ValueError(f"Unsupported dtype {psi.dtype}")

    def _prepare(self, psi, M, targets, n):
        """Common setup for a cuStateVec matrix application.

        Args:
            psi: State vector (cupy array).
            M: Matrix, numpy or cupy.
            targets: Target qubits.
            n: Number of qubits.

        Returns:
            Tuple (dt, compute, M_np, targets_cs): data type, compute type, the matrix as a
            C-contiguous numpy array of psi's dtype, and targets in cuStateVec bit order.
        """
        dt = self._dt(psi)
        compute = self._cusv.ComputeType.COMPUTE_32F if psi.dtype == np.complex64 else self._cusv.ComputeType.COMPUTE_64F
        M_np = M.get() if hasattr(M, "get") else np.asarray(M)
        M_np = np.ascontiguousarray(M_np, dtype=psi.dtype)
        targets_cs = [n - 1 - q for q in reversed(targets)]
        return dt, compute, M_np, targets_cs

    def _workspace(self, ws):
        """Grow the workspace buffer to at least ws bytes; return its pointer (0 if ws is 0)."""
        if ws > self._ws_size:
            import cupy

            self._ws = cupy.empty(ws, dtype=cupy.uint8)
            self._ws_size = ws
        return self._ws.data.ptr if ws > 0 else 0

    def _apply_batched(self, psi, M, targets, n):
        """Apply a matrix to a batched state vector using cuStateVec.

        Args:
            psi: State vector (cupy array) with shape (B, 2**n).
            M: Matrix to apply, (d, d) or (B, d, d).
            targets: Target qubits.
            n: Number of qubits.

        Returns:
            The updated state vector.
        """
        dt, compute, M_np, targets_cs = self._prepare(psi, M, targets, n)
        B = psi.shape[0]
        if M_np.ndim == 2:
            map_type = self._cusv.MatrixMapType.BROADCAST
            matrix_indices = [0] * B
            n_matrices = 1
        else:
            map_type = self._cusv.MatrixMapType.MATRIX_INDEXED
            matrix_indices = list(range(B))
            n_matrices = B
        ws = self._cusv.apply_matrix_batched_get_workspace_size(
            self._handle, dt, n, B, 1 << n, map_type, matrix_indices,
            M_np.ctypes.data, dt, self._cusv.MatrixLayout.ROW, 0, n_matrices,
            len(targets_cs), 0, compute
        )
        ws_ptr = self._workspace(ws)
        self._cusv.apply_matrix_batched(
            self._handle, psi.data.ptr, dt, n, B, 1 << n, map_type,
            matrix_indices, M_np.ctypes.data, dt, self._cusv.MatrixLayout.ROW, 0,
            n_matrices, targets_cs, len(targets_cs), [], [], 0, compute, ws_ptr, ws
        )
        return psi

    def apply(self, psi, M, targets, n):
        """Apply a matrix to the state vector using cuStateVec.

        Args:
            psi: State vector (cupy array), 1-D or batched (B, 2**n).
            M: Matrix to apply.
            targets: Target qubits.
            n: Number of qubits.

        Returns:
            The updated state vector.
        """
        if psi.ndim == 2:
            return self._apply_batched(psi, M, targets, n)
        dt, compute, M_np, targets_cs = self._prepare(psi, M, targets, n)
        ws = self._cusv.apply_matrix_get_workspace_size(
            self._handle, dt, n, M_np.ctypes.data, dt,
            self._cusv.MatrixLayout.ROW, 0, len(targets_cs), 0, compute
        )
        ws_ptr = self._workspace(ws)
        self._cusv.apply_matrix(
            self._handle, psi.data.ptr, dt, n, M_np.ctypes.data, dt,
            self._cusv.MatrixLayout.ROW, 0, targets_cs, len(targets_cs), [], [],
            0, compute, ws_ptr, ws
        )
        return psi

    def expect_pauli(self, psi, xmask, zmask, ny, n):
        """<psi|P|psi> (real) for the Pauli string given by masks; mask bit p is cuStateVec bit p."""
        if psi.ndim == 2:  # batched states use the inherited CuPy path
            return super().expect_pauli(psi, xmask, zmask, ny, n)
        bits = [p for p in range(n) if ((xmask | zmask) >> p) & 1]
        if not bits:
            return 1.0
        P = self._cusv.Pauli
        ops = [P.Y if (xmask >> p) & 1 and (zmask >> p) & 1 else P.X if (xmask >> p) & 1 else P.Z for p in bits]
        dt = self._dt(psi)
        out = np.zeros(1, dtype=np.float64)
        self._cusv.compute_expectations_on_pauli_basis(
            self._handle, psi.data.ptr, dt, n, out.ctypes.data, [ops], 1, [bits], [len(bits)]
        )
        return float(out[0])

    def sample_indices(self, psi, shots, seed):
        """Sample basis-state indices with the cuStateVec sampler (no state-sized temporaries)."""
        if shots == 0:
            return np.empty(0, dtype=np.int64)
        import cupy

        n = psi.shape[-1].bit_length() - 1
        dt = self._dt(psi)
        sampler, ws_size = self._cusv.sampler_create(self._handle, psi.data.ptr, dt, n, shots)
        try:
            ws = cupy.empty(ws_size, dtype=cupy.uint8) if ws_size > 0 else None
            self._cusv.sampler_preprocess(self._handle, sampler, ws.data.ptr if ws is not None else 0, ws_size)
            r = np.sort(np.random.default_rng(seed).random(shots))
            out = np.empty(shots, dtype=np.int64)
            self._cusv.sampler_sample(
                self._handle, sampler, out.ctypes.data, list(range(n)), n, r, shots,
                self._cusv.SamplerOutput.ASCENDING_ORDER,
            )
        finally:
            self._cusv.sampler_destroy(sampler)
        return out

    def marginal_probabilities(self, psi, qubits, n):
        qubits = [int(q) for q in qubits]
        dt = self._dt(psi)
        out = np.zeros(1 << len(qubits), dtype=np.float64)
        order = [n - 1 - q for q in reversed(qubits)]
        self._cusv.abs2sum_array(self._handle, psi.data.ptr, dt, n, out.ctypes.data, order, len(order), [], [], 0)
        return out

    def __del__(self):
        """Clean up the CuStateVec handle."""
        if self._handle is not None:
            try:
                self._cusv.destroy(self._handle)
            except Exception:  # noqa: BLE001, S110
                pass


BACKENDS = {cls.name: cls for cls in [InplaceBackend, ReshapeBackend, BatchedBackend, CustatevecBackend]}


def make_backend(name, xp):
    """Create a backend instance by name.

    Args:
        name: Backend name
        xp: Array module (numpy or cupy)

    Returns:
        Backend instance

    Raises:
        ValueError: If name is not recognized
    """
    try:
        return BACKENDS[name](xp)
    except KeyError:
        raise ValueError(f"Unknown backend '{name}'; valid names are: {', '.join(sorted(BACKENDS))}")
