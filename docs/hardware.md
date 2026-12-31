# Hardware and development setup

Every method runs on the CPU; a GPU makes the large ones faster. What changes with the hardware
is the **memory budget**, which decides the largest exact state vector and so which method the
planner picks.

## The memory budget

| Device | Where the budget comes from |
|---|---|
| A discrete GPU (CuPy) | The free memory the CUDA runtime reports |
| A unified-memory GPU (GB10) or the CPU | What the OS says is available (`MemAvailable`; `vm_stat` on macOS, `GlobalMemoryStatusEx` on Windows), minus `QTLESS_RESERVE_GB` (default 8, or half of what is available if that is less) |
| Inside a container with a memory limit | The cgroup limit, while the host has that much to spare |
| A profile (below) | That card's memory, whatever this machine has |

`plan.explain()` and `qtless-doctor` print the budget and its source. At complex64 a state
vector of n qubits takes 2^(n+3) bytes, and the planner fills at most 90% of the budget.

## Device profiles

`device="rtx4090"` (or `QTLESS_DEVICE=rtx4090`, or `qtless-server --device rtx4090`) plans as
that card would while running on whatever this machine has, so a plan can be checked on a
laptop before it runs on the card.

| Profile | Memory budget | Exact state vector (complex64) |
|---|---|---|
| `rtx3060` | 12 GB | 30 qubits |
| `rtx4060ti`, `rtx4070tisuper`, `rtx4080` | 16 GB | 30 qubits |
| `rtx3090`, `rtx4090`, `rx7900xtx` | 24 GB | 31 qubits |
| `rtx5090` | 32 GB | 31 qubits |
| `gb10` | 128 GB | 33 qubits (the profile ignores the reserve and other processes) |

## qtless-doctor

`qtless-doctor` (or `python -m qtless.doctor`) is the first thing to run on a new machine. It
reports the memory budget and its source, checks that GPU results match a CPU double-precision
reference, and times state vectors of growing size to print effective GB/s. The timing goes up to
30 qubits on a GPU and 24 on the CPU (or one below the state-vector limit), which takes several
minutes on a CPU; `--max-qubits 20` stops earlier.

## GPU extras

On an NVIDIA GPU add the extra that matches the CUDA version: `cuda12`, `cuda13`, or `gpu` (CUDA
13 with cuQuantum). AMD GPUs work through CuPy's ROCm build (`cupy-rocm-*`), installed by hand.

## Development setup (GB10 / CUDA 13)

The environment is pinned in `uv.lock` (Python 3.12, aarch64 and x86_64 Linux). One
command builds `.venv` from it, removing anything not in the lock:

```
uv sync --extra gpu --extra test --extra oracle --extra mcp --extra ai --extra ai-openai --extra ai-bedrock
.venv/bin/python -m qtless.doctor            # budget, limits, GPU vs CPU check, bandwidth
scripts/check.sh                             # tests twice: forced CPU, then GPU
scripts/check.sh --quick                     # same, without tests marked slow
scripts/check.sh --slow                      # only the slow exactness validation suite
```

`gpu` is CuPy + cuQuantum for CUDA 13; `oracle` is Qiskit + Aer, used as a reference in
tests. After changing dependencies in `pyproject.toml`, run `uv lock` and commit
`uv.lock`. Without uv, `pip install -e ".[gpu,test,oracle]"` (or `".[cuda12,test]"` on
CUDA 12 hosts) installs the same extras unpinned.

## On a GB10 (DGX Spark class)

The GB10 is an ARM (aarch64) machine whose Blackwell GPU shares 128 GB of unified memory
with the CPU. The exact state vector is budgeted from what the OS says is available,
minus `QTLESS_RESERVE_GB` (default 8) for other services: with ~55 GB free that is 32
qubits at complex64, against 31 on a 24 GB card.

```
uv sync --extra gpu --extra test --extra oracle --extra mcp --extra ai --extra ai-openai --extra ai-bedrock
.venv/bin/python -m qtless.doctor
.venv/bin/python -m qtless.server --host 0.0.0.0
```
