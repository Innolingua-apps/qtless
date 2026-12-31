# Contributing to qtless

Thank you for helping. Bug reports, fixes, new engines and tools, documentation and benchmark
results from your hardware are all welcome. Everyone taking part follows the
[code of conduct](CODE_OF_CONDUCT.md). Report security problems privately, as
[SECURITY.md](SECURITY.md) says, not in an issue.

## Set up

You need Python 3.10 or newer. A GPU is optional: every test that needs one is skipped without it.

With pip, in a virtual environment:

```bash
git clone https://github.com/Innolingua-apps/qtless && cd qtless
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,mcp,ai]"          # dev = pytest + the pinned ruff
```

With [uv](https://docs.astral.sh/uv/), which installs the exact versions in `uv.lock`:

```bash
uv sync --extra dev --extra mcp --extra ai          # add --extra gpu on an NVIDIA CUDA 13 machine
```

`qtless-doctor` then shows what this machine can simulate. [docs/hardware.md](docs/hardware.md)
covers the GPU extras.

## Run the checks

```bash
ruff check .                            # lint, as CI runs it
python -m pytest -q tests               # the suite; add -m "not slow" for a faster pass
scripts/check.sh                        # lint, then the suite twice: forced onto the CPU, then the GPU
```

`scripts/check.sh` uses `.venv/bin/python` (set `PYTHON` for another); `--quick` leaves out slow
tests and `--slow` runs only them. CI runs lint, the suite on the CPU with Python 3.10 to 3.13
without slow tests, and a plain install on Linux, macOS and Windows.

Tests say what they need with a marker, and `tests/conftest.py` decides what to skip:

| Marker | Needs | Without it |
|---|---|---|
| `gpu` | CuPy and a GPU | skipped |
| `oracle` | qiskit-aer (`pip install -e ".[oracle]"`), the reference simulator | skipped |
| `slow` | time: the exactness validation suite | runs; `-m "not slow"` leaves it out |
| `needs_mcp_script` | the `qtless-mcp` console script, installed by `pip install -e .` | skipped |
| `ai_live` | a real model and an API key; it spends a few cents | skipped unless `QTLESS_AI_LIVE=1` |
| `ai_local` | Ollama with `qwen3-coder:30b`; free | skipped unless `QTLESS_AI_LOCAL=1` |

A test file never skips itself; add a marker instead. Tests never touch your own `~/.qtless` or
AI settings: the fixtures point them at temporary directories.

### Browser checks

The web IDE and its chat are checked in a real Chromium by `bench/*_check.js`. They need
Node.js 20 or newer, once:

```bash
cd bench && npm install && npx playwright-core install chromium
```

Then `bench/run_checks.sh` runs every check, each on its own server with a temporary store and a
scripted model (no key needed). Name checks to run only those, for example
`bench/run_checks.sh ide_run_check`. Run them when you change anything under `qtless/web/` or a
web route.

## Make a change

- **Tests first.** Write a test that fails without your change, then make it pass. A bug fix
  comes with the test that reproduces the bug.
- **Small commits**, each with one purpose and a message that says why. Keep refactors apart
  from behaviour changes.
- **No new dependencies** without discussing them in an issue first. The core needs only NumPy.
- Keep style to what `ruff check` accepts; lines go up to 140 characters.
- Update the docs a change affects: README.md, the pages in `docs/`, and a line in CHANGELOG.md
  under the version being prepared.

### Adding a simulation method

1. Write the engine as a module in `qtless/` against the NumPy API, taking the array module from
   the device (`dev.xp`), so CuPy runs it unchanged on a GPU.
2. Run it from `simulate` in `qtless/api.py` (the branch per method), and report how exact the
   result is: exact, bounded with a bound, or estimated with an estimate.
3. Teach `qtless/planner.py` when to choose it and why. `plan.explain()` must name it, and
   the methods it ruled out must say why.
4. Test it against the brute-force reference in `tests/test_engines.py` (`ref_state`,
   `ref_expect`), and against Aer under the `oracle` marker where the circuit allows.

### Adding a tool

The MCP server and the in-app chat share one set of tools, registered in `qtless/tools/`:

1. Add a function to `sim.py`, `projects.py` or `search_tools.py` under
   `@registry.tool(description=...)`. Its type-annotated arguments become the tool's schema.
   Write the description for a model: what the tool does, when to use it, what it returns.
2. Raise errors as `[code] message` with a `Next:` step, like the tools next to it.
3. Test it through the registry, like the `tests/test_mcp_*.py` files do.
4. Run `python scripts/readme_tools.py` to update the tool lists in README.md and
   docs/mcp.md (`tests/test_readme.py` fails until you do).

## Send it

Open a pull request against `main`. Describe what changed and why, say how you tested it (which
checks ran, on which hardware), and link the issue it closes. The template asks for the same.
CI must be green. If your change touches the GPU path and you have no GPU, say so, and a
maintainer will run the GPU pass.

By contributing you agree that your work is released under the [MIT License](LICENSE).
