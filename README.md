# Qtless

A quantum circuit simulator built around one idea: **you say what you want to
measure, Qtless decides how to compute it on the hardware you have, and tells
you how exact the answer is.**

```python
import qtless as ql
import numpy as np

c = ql.Circuit(60)                     # a 1-D kicked Ising chain: far too wide for a state vector
for _ in range(8):
    for q in range(60):
        c.rx(0.6, q)
    for q in [*range(0, 59, 2), *range(1, 59, 2)]:
        c.rzz(-np.pi / 2, q, q + 1)

r = ql.simulate(c, "Z30")
print(r)                               # Result(method=lightcone, <O>=0.64486, exact, 2.5s)
print(r.plan.explain())                # which method, why, memory, what was ruled out
print(ql.simulate(c, "Z30", depolarizing=0.01))   # noise: Pauli propagation, with an error bound
```

## Install

Python 3.10 or newer on Linux, macOS or Windows; no GPU needed (the CPU runs every method).

```bash
pip install "qtless[ai,mcp]"
qtless-doctor          # what this machine can simulate: memory budget, CPU or GPU
qtless-server          # the web app on http://127.0.0.1:8000
```

`pip install qtless` gives the simulator alone (`import qtless`). `mcp` adds the MCP server
(`qtless-mcp`) and `ai` the model providers; the in-app chat needs both `ai` and `mcp`. The newest code:
`pip install "qtless[ai,mcp] @ git+https://github.com/Innolingua-apps/qtless"`. From a checkout:
`pip install -e ".[ai,mcp,test]"`, then `python -m pytest -q tests`.
On an NVIDIA GPU add `cuda12`, `cuda13` or `gpu` (CUDA 13 with cuQuantum); see
[docs/hardware.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/hardware.md) for the pinned uv environment.

In a container without a GPU: `docker compose up -d qtless-cpu` (or `docker build -f
Dockerfile.cpu .`), the web app on 127.0.0.1:8000; see [docs/deploy.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/deploy.md) for the GPU image.

## First run

`qtless-server` opens an IDE in the browser: notebooks of circuit, run, sweep and markdown cells,
a live plan that says which method a circuit will use before you run it, and an AI pane.

![The IDE running the MaxCut tutorial](https://raw.githubusercontent.com/Innolingua-apps/qtless/main/docs/web-app.png)

Start with **Tutorials** in its left rail: eleven short notebooks, from a first circuit to QAOA
and setting up the AI. It listens on this machine only; [docs/deploy.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/deploy.md) covers the rest.

## Why

Today a researcher picks a simulator *method* first (state vector, stabilizer, tensor network,
MPS, Pauli propagation), each in a different library with a different API, and learns its limits
by running out of memory. On a consumer GPU that wall comes fast: an exact state vector of 32
qubits is 32 GB. Past ~31 qubits the state of the art is not a bigger state vector; it is choosing
the method that matches the circuit's structure. Qtless makes that choice and explains it.

## What "on par with the state of the art" means on a consumer GPU

| Workload | State-of-the-art reference | Qtless on a 16-24 GB card |
|---|---|---|
| Exact state vector | cuStateVec / qsim / Aer-GPU: memory-bound, gate fusion | Same wall: 30 qubits (16 GB) / 31 qubits (24 GB) at complex64, in-place kernels with no second copy, fused gates up to 4-5 qubits |
| Clifford circuits | Stim, Aer stabilizer | Tableau engine, thousands of qubits; any 1-2 qubit Clifford matrix is detected, not just H/S/CX |
| Local observables on wide shallow circuits | Light-cone reduction (used in Aer, qsim) | Automatic per-observable light-cone slicing, exact |
| Low-entanglement circuits (1-D, shallow) | MPS (ITensor, quimb, Aer MPS) | MPS with provable bond bounds; exact when the bound fits, otherwise truncated with reported fidelity |
| Wide entangled circuits, expectation values (e.g. IBM 127-qubit utility experiment) | Pauli propagation / sparse Pauli dynamics | Bit-packed Pauli propagation with a rigorous error bound and near-free depolarizing noise |
| Algorithm development (VQE, QAOA) | Adjoint differentiation in PennyLane-Lightning / Qulacs | Adjoint gradients and batched parameter sweeps in one pass |

`python bench/bench.py --quick` measures these on your machine (drop `--quick` for the full sizes).

## Architecture

```
qtless.simulate(circuit, observable, shots, device)
        │
        ▼
   planner.make_plan ── device budget (memGetInfo, OS/cgroup on unified memory, or a profile)
        │                 Clifford check · light-cone widths · MPS bond bounds
        ▼
 ┌────────────┬─────────────┬────────────┬─────────┬────────────┐
 │ stabilizer │ statevector │ lightcone  │   mps   │ pauliprop  │
 │  exact     │ exact       │ exact      │ exact / │ approx +   │
 │  O(n²)     │ O(2ⁿ)       │ O(2^cone)  │ approx  │ error bound│
 └────────────┴─────────────┴────────────┴─────────┴────────────┘
     NumPy API throughout; CuPy swaps in for NVIDIA (CUDA) or AMD (ROCm)
```

Conventions: qubit 0 is the most significant bit; Pauli strings are written
`"Z0 Z5"`, `"XXI"`, or `{"Z0 Z1": 0.5, "X2": 1}`.

Public surface: `qtless` as imported above (the names in `qtless.__all__`), `qtless.qasm`
(OpenQASM in and out), `qtless.store.Store` (the experiment store) and the console scripts
`qtless-server`, `qtless-doctor` and `qtless-mcp`. `tools`, `server`, `chat`, `searchrun`, `ai`
and `backends` are internal and may change between versions; `bench/` calibrates engine
internals and imports them directly. Each engine is described in [docs/python.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/python.md).

In daily use on a GB10 (DGX Spark class). The suite has 1,300 tests and checks every engine against
an independent brute-force simulator (and a density-matrix reference for noise); state vectors
match Qiskit Aer to overlap 1.00000.

## Python API and the store

Circuits come from the builder, OpenQASM (`qasm.parse`), Qiskit (`from_qiskit`) or named families;
`record=True` keeps a run in the experiment store, a SQLite file in `~/.qtless`:

```python
from qtless.store import Store

r = ql.simulate(c, "Z30", record=True)
s = Store()
s.add_note(r.run_id, "light cone of 15 qubits", author="me")
print(s.runs(circuit=c))               # every run of this circuit
```

[docs/python.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/python.md) has the engines, bringing circuits in, and the whole store API.

## MCP server

`qtless-mcp` serves qtless to Claude Code or any MCP client over stdio (or HTTP, with a token).
Register it, for example in `.mcp.json`:

```json
{"mcpServers": {"qtless": {"type": "stdio", "command": "qtless-mcp"}}}
```

Its tools, the same ones the in-app chat uses:

<!-- tools:start -->
- **Simulate**: `info`, `circuit_validate`, `circuit_describe`, `plan`, `run`, `sweep`, `optimize`, `baseline`
- **Projects and the experiment store**: `project_create`, `problem_define`, `problem_list`, `project_list`, `project_note`, `project_summary`, `runs_query`, `run_get`, `run_annotate`, `runs_compare`
- **Algorithm search (MaxCut)**: `recipe_help`, `recipe_validate`, `suite_create`, `suite_list`, `suite_get`, `candidate_add`, `evaluate`, `leaderboard`, `candidate_decide`, `search_start`, `search_status`, `search_stop`, `search_review`
<!-- tools:end -->

[docs/mcp.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/mcp.md) has each tool, the error codes, jobs and the HTTP setup; the in-app
chat, its providers (Anthropic, OpenAI-compatible, Bedrock) and caps are in [docs/ai.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/ai.md).

## Development

```bash
pip install -e ".[ai,mcp,test]"        # or: uv sync --extra test --extra mcp --extra ai
python -m pytest -q tests
python examples/quickstart.py
scripts/check.sh                       # the suite twice: forced onto the CPU, then the GPU
```

The IDE and its chat are checked in a real Chromium by `bench/*_check.js` (Playwright). Once:

```
cd bench && npm install && npx playwright-core install chromium
```

Then `bench/run_checks.sh` runs every check on its own scripted server (a temporary store, a fake
model, no key); name checks to run a few. Logs and screenshots land under `OUT` (default
`/tmp/qtless-checks`); `LIVE=1` with a key adds the checks that need a real model.

## More

| Page | What it covers |
|---|---|
| [docs/deploy.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/deploy.md) | Server options, the LAN and a tailnet, DNS rebinding, containers, systemd, environment variables |
| [docs/ai.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/ai.md) | The chat, `ai.toml`, providers and keys, Test, long chats, spend and caps |
| [docs/mcp.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/mcp.md) | Every MCP tool with its arguments, errors, jobs and the GPU queue, MCP over HTTP and its token |
| [docs/python.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/python.md) | Engines, circuits from QASM, Qiskit and families, the experiment store |
| [docs/hardware.md](https://github.com/Innolingua-apps/qtless/blob/main/docs/hardware.md) | The memory budget, device profiles, `qtless-doctor`, GPU extras, the pinned uv environment, the GB10 |

MIT licensed; see [LICENSE](https://github.com/Innolingua-apps/qtless/blob/main/LICENSE). To contribute, start with [CONTRIBUTING.md](https://github.com/Innolingua-apps/qtless/blob/main/CONTRIBUTING.md).
