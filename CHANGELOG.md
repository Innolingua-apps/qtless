# Changelog

Each release lists what changed for people using qtless. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/): while the version is 0.x, a minor release may change
the public surface (the names in `qtless.__all__`, `qtless.qasm`, `qtless.store.Store` and the
console scripts).

## [0.1.1] - 2027-01-01

### Added

- qtless is on PyPI: `pip install "qtless[ai,mcp]"`, or `pip install qtless` for the simulator alone.

### Fixed

- The installed package now carries the license notices of the web libraries it bundles
  (`THIRD_PARTY_NOTICES.md`).

## [0.1.0] - 2026-12-31

The first public release.

### Added

- `qtless.simulate`: one call for an observable, samples or both. The planner picks the method
  from the circuit's structure and the device's memory, and every result says how exact it is
  (exact, bounded, estimated or sampled).
- Methods: stabilizer tableau, state vector (complex64 in place, gate fusion, batched parameters,
  adjoint gradients), light-cone slicing, matrix product states with tracked truncation, Pauli
  propagation with a rigorous error bound, tensor-network contraction, and noisy trajectories.
- Noise: depolarizing, amplitude damping and readout error.
- Circuits from the builder, OpenQASM 2 and 3 basics, Qiskit, and named families (GHZ, QAOA MaxCut,
  kicked Ising on line, grid and heavy-hex lattices).
- Parameter sweeps in one batched pass, and BFGS optimisation on exact gradients.
- The experiment store: recorded runs with their provenance, notes, tags, links, comparison and
  re-running, with projects that gather runs under a goal.
- `qtless-server`: a web IDE with notebooks, a live plan, plots, tutorials and an AI pane over the
  same tools, with Anthropic, OpenAI-compatible and Amazon Bedrock providers and spend caps.
  Three themes, Midnight by default.
- `qtless-mcp`: the tools for Claude Code and other MCP clients, over stdio or token-protected HTTP.
- Algorithm search for MaxCut: circuit recipes, frozen instance suites, evaluations, a
  leaderboard and an autonomous search loop with caps.
- `qtless-doctor`: what this machine can simulate, and a GPU check against a CPU reference.
- A memory budget read from the machine, with 8 GiB (or half of what is available, if that is less)
  left for other processes; `QTLESS_RESERVE_GB` changes it.
- CPU and CUDA container images.
