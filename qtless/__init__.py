"""Qtless: a quantum circuit simulator that picks the right method for your hardware.

Public surface: the names in `__all__` below, `qtless.qasm` (OpenQASM in and out), `qtless.store.Store`
(the experiment store) and the console scripts `qtless-server`, `qtless-doctor` and `qtless-mcp`.
The rest (`tools`, `server`, `chat`, `searchrun`, `ai`, `backends`, the engines' internals) is
internal and may change between versions."""
from .api import Exactness, Result, simulate
from .circuit import Circuit, Param, decompose_to_2q, lightcone, random_circuit
from .device import get_device
from .mps import MPS
from .pauli import PauliSum
from .pauliprop import PauliPropagator
from .planner import make_plan
from .qiskit_io import from_qiskit
from .sampling import expectation_from_counts
from .stabilizer import Stabilizer, is_clifford
from .statevector import StateVector

__all__ = [
    "Circuit", "Exactness", "from_qiskit", "expectation_from_counts", "Param", "PauliSum", "Result", "simulate", "make_plan", "get_device",
    "StateVector", "Stabilizer", "MPS", "PauliPropagator", "is_clifford",
    "lightcone", "decompose_to_2q", "random_circuit",
]
__version__ = "0.1.1"
