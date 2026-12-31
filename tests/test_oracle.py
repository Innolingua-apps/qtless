import numpy as np
import pytest

from qtless import random_circuit
from qtless.statevector import StateVector

pytestmark = pytest.mark.oracle


@pytest.mark.parametrize("n", [2, 5, 10])
@pytest.mark.parametrize("engine", ["reshape", "inplace"])
def test_statevector_matches_aer(n, engine):
    from oracle import aer_statevector

    c = random_circuit(n, 8, seed=n)
    got = StateVector(n, "cpu", dtype=np.complex128, engine=engine).run(c).statevector()
    assert abs(np.vdot(aer_statevector(c), got)) > 1 - 1e-10


@pytest.mark.gpu
def test_gpu_backends_match_aer():
    from oracle import aer_statevector

    n = 12
    c = random_circuit(n, 10, seed=3)
    ref = aer_statevector(c)
    for engine in ("inplace", "reshape", "custatevec"):
        got = StateVector(n, "gpu", dtype=np.complex64, engine=engine).run(c).statevector()
        assert abs(np.vdot(ref, got)) > 1 - 1e-5, engine


def test_aer_runs_outside_the_test_process():
    """Aer next to cupy/cuQuantum segfaulted the gpu pass now and then."""
    import sys

    from oracle import aer_statevector

    c = random_circuit(3, 4, seed=1)
    got = StateVector(3, "cpu", dtype=np.complex128).run(c).statevector()
    assert abs(np.vdot(aer_statevector(c), got)) > 1 - 1e-10
    assert "qiskit_aer" not in sys.modules
