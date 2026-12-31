# Experiments

One-off measurements behind numbers in the code and docs; each script says at the top what it
measured and how to run it. They are not checks: nothing runs them, and none needs a server.

- `fusion_sweep.py` — gate-fusion width sweep on cuStateVec (the widths in `qtless/statevector.py`).
- `mps_fidelity.py` — truncated MPS against the exact state vector, by bond dimension.
- `pauliprop_gpu.py` — Pauli propagation on CPU against GPU and the `gpu_from` switch-over (`qtless/api.py`).
- `gb10_stack.py` — stack measurements (time, memory) on the dev server, an NVIDIA GB10.
