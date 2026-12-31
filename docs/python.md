# Python API

The front page shows `ql.simulate`. This page covers the engines behind it, bringing circuits in
from files and other libraries, and the experiment store.

## Engines

* `statevector.py`: complex64 by default (consumer GPUs have 1/64-rate FP64).
  Greedy gate fusion merges gates on disjoint qubits into blocks. The `inplace`
  engine gathers and scatters amplitudes in bounded chunks with the same index
  arithmetic as a CUDA kernel, so peak memory is the state itself. Batched
  parameters (`{"theta": array}`) run B circuits in one pass. `gradient()` is
  adjoint differentiation.
* `stabilizer.py`: Aaronson-Gottesman tableau, vectorized; Clifford tables are
  derived from gate matrices.
* `mps.py`: canonical-form MPS, SVD truncation, discarded weight tracked;
  vectorized sampling.
* `pauliprop.py`: Heisenberg-picture propagation over uint64-packed Pauli
  strings; each gate's Pauli transfer matrix is derived from its unitary, so
  every gate in the library works. Dropped |coeff| sums give an error bound.
* `planner.py`: picks the method and explains it (`plan.explain()`).
* `api.py`: `simulate`, its request checks (`check_request`) and noise routing
  (`plan_for`); `sweep.py`: a parameter grid in one batched pass or point by
  point. The MCP tools and the web routes are thin layers over these.

## Bringing circuits in

```python
from qtless import qasm, from_qiskit

c = qasm.parse(open("circuit.qasm").read())  # OpenQASM 2, or OpenQASM 3 basics (qubit[n], input angles)
c = from_qiskit(qc)                          # needs qiskit; qubit i stays qubit i, so "Z0" is the same qubit
```

Counts bitstrings and state-vector indices read reversed between the two: qtless writes
qubit 0 first, qiskit writes it last.

Common families are built by name: `families.build({"family": "kicked_ising", "lattice":
"heavy_hex", "steps": 20, "theta_h": 0.8})` (also `ghz`, `qaoa_maxcut`; the lattices are
`line`, `grid` and IBM Eagle's 127-qubit `heavy_hex`). Angles can be symbols such as
`"theta"`. The MCP tools take the same object as `circuit`, or `{"path": "file.qasm"}` (or
`.json`) for a file under `QTLESS_CIRCUIT_ROOT` (default: the server's working directory), so
large circuits never pass through the model.

## Experiment store

Record runs, find them again, and compare them (SQLite in `$QTLESS_HOME`, default `~/.qtless`):

```python
import qtless as ql
from qtless.store import Store

r = ql.simulate(circ, "Z0 Z1", record=True)          # r.run_id; a failure to record only warns
s = Store()
s.tag(r.run_id, "qaoa", "baseline")
s.add_note(r.run_id, "landscape too flat at p=2", author="ai")

s.runs(run_id=r.run_id)                               # one run, as a summary row
s.runs(circuit=circ)                                  # every run of this circuit (or pass its hash)
s.runs(method="pauliprop", tag="qaoa", since="2026-10-01", until="2026-10-31")
s.runs(note="too flat")                               # text in any of a run's notes
s.link(run_b, run_a)                                  # run_b was derived from run_a (kind="compares" for side by side)
print(s.chain_text(run_b))                            # the whole thread, root first, with notes
print(s.compare_table(run_a, run_b))                  # what differs, side by side; compare() gives rows
s.rerun(r.run_id)                                     # re-execute from the record alone
s.save_array(r.run_id, "state", psi); s.load_array(r.run_id, "state", mmap=True)
```

Summary rows carry id, time, circuit hash, observable, shots, method, device, seed,
expectation, exactness (`kind`, `bound`, `estimate`) and tags. Runs are append-only;
corrections go in notes.
