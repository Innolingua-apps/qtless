"""Gate library.

Conventions used everywhere in qtless:
  * Qubit 0 is the most significant bit of a basis index ("big-endian"), so a
    state tensor of shape (2,)*n has axis q == qubit q.
  * A k-qubit gate applied to qubits (q0, q1, ...) has a 2^k x 2^k matrix whose
    row/column index puts q0 in the most significant position.
  * Pauli labels are (x, z) bit pairs: I=(0,0), X=(1,0), Z=(0,1), Y=(1,1),
    with local label index x + 2z (I=0, X=1, Z=2, Y=3).
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

import numpy as np

C = np.complex128

I2 = np.eye(2, dtype=C)
X = np.array([[0, 1], [1, 0]], dtype=C)
Y = np.array([[0, -1j], [1j, 0]], dtype=C)
Z = np.array([[1, 0], [0, -1]], dtype=C)
PAULI_1Q = [I2, X, Z, Y]  # indexed by local label x + 2z
_HM = np.array([[1, 1], [1, -1]], dtype=C) / math.sqrt(2)


def _rot(P: np.ndarray) -> Callable[[float], np.ndarray]:
    d = P.shape[0]

    def f(t: float) -> np.ndarray:
        return math.cos(t / 2) * np.eye(d, dtype=C) - 1j * math.sin(t / 2) * P

    return f


def _drot(P: np.ndarray) -> Callable[[float], np.ndarray]:
    d = P.shape[0]

    def f(t: float) -> np.ndarray:
        return -0.5 * math.sin(t / 2) * np.eye(d, dtype=C) - 0.5j * math.cos(t / 2) * P

    return f


def _phase(t: float) -> np.ndarray:
    return np.array([[1, 0], [0, np.exp(1j * t)]], dtype=C)


def _dphase(t: float) -> np.ndarray:
    return np.array([[0, 0], [0, 1j * np.exp(1j * t)]], dtype=C)


def _controlled(U: np.ndarray) -> np.ndarray:
    d = U.shape[0]
    M = np.eye(2 * d, dtype=C)
    M[d:, d:] = U
    return M


def _dcontrolled(dU: np.ndarray) -> np.ndarray:
    d = dU.shape[0]
    M = np.zeros((2 * d, 2 * d), dtype=C)
    M[d:, d:] = dU
    return M


def _u3(theta: float, phi: float, lam: float) -> np.ndarray:
    c, s = math.cos(theta / 2), math.sin(theta / 2)
    return np.array(
        [[c, -np.exp(1j * lam) * s], [np.exp(1j * phi) * s, np.exp(1j * (phi + lam)) * c]],
        dtype=C,
    )


@dataclass(frozen=True)
class GateDef:
    name: str
    num_qubits: int
    num_params: int
    matrix: Callable[..., np.ndarray]
    # derivative of the matrix w.r.t. each parameter (only for 1-parameter gates)
    dmatrix: Callable[..., np.ndarray] | None = None


def _fixed(name: str, M: np.ndarray) -> GateDef:
    M = np.asarray(M, dtype=C)
    k = int(round(math.log2(M.shape[0])))
    return GateDef(name, k, 0, lambda: M)


XX = np.kron(X, X)
YY = np.kron(Y, Y)
ZZ = np.kron(Z, Z)
SWAP_M = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=C)
ISWAP_M = np.array([[1, 0, 0, 0], [0, 0, 1j, 0], [0, 1j, 0, 0], [0, 0, 0, 1]], dtype=C)
CCX_M = np.eye(8, dtype=C)
CCX_M[6:, 6:] = X

GATES: dict[str, GateDef] = {}
for _g in [
    _fixed("i", I2),
    _fixed("x", X),
    _fixed("y", Y),
    _fixed("z", Z),
    _fixed("h", _HM),
    _fixed("s", np.diag([1, 1j])),
    _fixed("sdg", np.diag([1, -1j])),
    _fixed("t", np.diag([1, np.exp(1j * math.pi / 4)])),
    _fixed("tdg", np.diag([1, np.exp(-1j * math.pi / 4)])),
    _fixed("sx", 0.5 * np.array([[1 + 1j, 1 - 1j], [1 - 1j, 1 + 1j]])),
    _fixed("cx", _controlled(X)),
    _fixed("cy", _controlled(Y)),
    _fixed("cz", _controlled(Z)),
    _fixed("swap", SWAP_M),
    _fixed("iswap", ISWAP_M),
    _fixed("ccx", CCX_M),
    GateDef("rx", 1, 1, _rot(X), _drot(X)),
    GateDef("ry", 1, 1, _rot(Y), _drot(Y)),
    GateDef("rz", 1, 1, _rot(Z), _drot(Z)),
    GateDef("p", 1, 1, _phase, _dphase),
    GateDef("rxx", 2, 1, _rot(XX), _drot(XX)),
    GateDef("ryy", 2, 1, _rot(YY), _drot(YY)),
    GateDef("rzz", 2, 1, _rot(ZZ), _drot(ZZ)),
    GateDef("crz", 2, 1, lambda t: _controlled(_rot(Z)(t)), lambda t: _dcontrolled(_drot(Z)(t))),
    GateDef("cp", 2, 1, lambda t: _controlled(_phase(t)), lambda t: _dcontrolled(_dphase(t))),
    GateDef("u3", 1, 3, _u3),
]:
    GATES[_g.name] = _g


# ---------------------------------------------------------------------------
# Pauli transfer machinery, shared by the stabilizer and Pauli-propagation
# engines: how a gate maps Pauli operators onto Pauli operators.
# ---------------------------------------------------------------------------
def local_pauli(idx: int, k: int) -> np.ndarray:
    """Matrix of local Pauli with index sum_j label_j * 4**j (j = gate position)."""
    M = np.ones((1, 1), dtype=C)
    for j in range(k):
        M = np.kron(M, PAULI_1Q[(idx >> (2 * j)) & 3])
    return M


def pauli_transfer(U: np.ndarray, heisenberg: bool) -> np.ndarray:
    """R[a, b] with  V P_a V^dagger = sum_b R[a, b] P_b  (real for unitary V).

    heisenberg=True uses V = U^dagger (operator evolution G^dag P G),
    heisenberg=False uses V = U (Schroedinger conjugation G P G^dag).
    """
    d = U.shape[0]
    k = int(round(math.log2(d)))
    V = U.conj().T if heisenberg else U
    Ps = [local_pauli(i, k) for i in range(4**k)]
    R = np.empty((4**k, 4**k))
    for a, Pa in enumerate(Ps):
        M = V @ Pa @ V.conj().T
        for b, Pb in enumerate(Ps):
            R[a, b] = np.real(np.trace(Pb @ M)) / d
    R[np.abs(R) < 1e-12] = 0.0
    return R


def clifford_table(U: np.ndarray, heisenberg: bool = False):
    """If U is Clifford return (out_index, sign) arrays over local Pauli indices, else None."""
    R = pauli_transfer(U, heisenberg)
    out = np.empty(R.shape[0], dtype=np.int64)
    sign = np.empty(R.shape[0], dtype=np.int8)
    for a in range(R.shape[0]):
        nz = np.flatnonzero(R[a])
        if len(nz) != 1 or abs(abs(R[a, nz[0]]) - 1) > 1e-9:
            return None
        out[a] = nz[0]
        sign[a] = 1 if R[a, nz[0]] > 0 else -1
    return out, sign


def operator_schmidt_rank(U: np.ndarray) -> int:
    """Operator Schmidt rank of a 2-qubit gate across its two qubits (1, 2 or 4)."""
    T = U.reshape(2, 2, 2, 2).transpose(0, 2, 1, 3).reshape(4, 4)
    s = np.linalg.svd(T, compute_uv=False)
    return int(np.sum(s > 1e-10 * s[0]))


@cache
def is_diagonal(name: str) -> bool:
    """True if the gate is diagonal in the computational basis for every parameter value
    (checked at generic angles, so u3 counts as non-diagonal even though u3(0, ...) is)."""
    g = GATES[name]
    M = g.matrix(*(0.37, 1.13, 2.29)[: g.num_params])
    return bool(np.allclose(M, np.diag(np.diag(M))))
