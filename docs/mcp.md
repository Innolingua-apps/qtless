# MCP server

`qtless-mcp` serves qtless to Claude Code (or any MCP client) over stdio. Install it with
`uv sync --extra mcp` (pip: `pip install 'qtless[mcp]'`; plus your other extras) and register it, for example in `.mcp.json`:

```json
{"mcpServers": {"qtless": {"type": "stdio", "command": "qtless/.venv/bin/qtless-mcp"}}}
```

## Tools

<!-- tools:start -->
**Simulate**

| Tool | What it does | Arguments |
|---|---|---|
| `info` | qtless version, the device it simulates on, its memory budget and where that budget came from, and the simulation methods available here. | none |
| `circuit_validate` | Check a circuit (OpenQASM 2/3 text, or JSON {num_qubits, ops: [{gate, qubits, params}]}) without running it. | `circuit` |
| `circuit_describe` | Summarise a circuit: qubits, gate counts, depth, two-qubit gate count, whether it is Clifford (then any width simulates exactly), symbolic parameters, and a text diagram when it has at most 16 qubits and 60 gates. | `circuit` |
| `plan` | Choose how a circuit would be simulated, without running it: the method, whether it is exact, memory needed against the device budget, and why the other methods were not chosen. | `circuit`, `observable?`, `shots?`, `params?`, `device?`, `max_bond?` |
| `run` | Simulate a circuit: the expectation of an observable (Pauli sum) and/or shots samples. | `circuit`, `observable?`, `shots?`, `params?`, `method?`, `device?`, `max_bond?`, `min_coeff?`, `depolarizing?`, `seed?`, `sampled_expectation?`, `record?`, `project?`, `timeout_s?` |
| `sweep` | Sweep one or two symbolic parameters over a grid and return the expectation at every point: axes=[{param, start, stop, points}] (one or two), other parameters fixed by params. | `circuit`, `observable`, `axes`, `params?`, `device?`, `detail?`, `record?`, `project?`, `timeout_s?` |
| `optimize` | Find the parameters that minimise an expectation (maximise: negate the observable), by BFGS on exact adjoint gradients (float64 state vector; up to the state-vector limit). | `circuit`, `observable`, `start?`, `params?`, `restarts?`, `max_iter?`, `seed?`, `device?`, `record?`, `project?`, `timeout_s?` |
| `baseline` | Exact classical reference values, so approximation ratios come from a tool. | `problem`, `edges?`, `observable?`, `num_qubits?`, `run_id?`, `device?`, `timeout_s?` |

**Projects and the experiment store**

| Tool | What it does | Arguments |
|---|---|---|
| `project_create` | Create a project: a named goal that recorded runs and notes gather under. | `name`, `goal?` |
| `problem_define` | Name an observable in a project. | `project`, `name`, `spec` |
| `problem_list` | List a project's named problems with their specs. | `project` |
| `project_list` | List projects: name, goal, number of runs. | none |
| `project_note` | Add a note to a project. | `name`, `text`, `kind?`, `author?` |
| `project_summary` | One-reply summary of a project: goal, run count, the best (lowest) value per observable with its exactness, the latest 10 runs, open questions and conclusions, and search runs with decisions waiting for review. | `name` |
| `runs_query` | Find stored runs (oldest first). | `note?`, `tag?`, `method?`, `circuit?`, `since?`, `until?`, `limit?` |
| `run_get` | One stored run in full: circuit hash, observable, params, device, plan, exactness, result, timings, versions and seed, plus its notes, tags and research thread (derived_from chain) as text. | `run_id` |
| `run_annotate` | Annotate a stored run: add a note (author 'ai' by default), tags, and/or record that it was derived_from an earlier run (builds the research thread run_get shows). | `run_id`, `note?`, `tags?`, `derived_from?`, `author?` |
| `runs_compare` | Compare two stored runs side by side: the fields that differ (method options only where they differ) and the difference between their expectations, as rows and as a text table. | `a`, `b` |

**Algorithm search (MaxCut)**

| Tool | What it does | Arguments |
|---|---|---|
| `recipe_help` | The circuit-recipe language: its grammar (steps, angles, the {l} {e} {v} placeholders, w for edge weights) with worked examples, and its JSON schema. | none |
| `recipe_validate` | Check a circuit recipe without running it: its canonical form, id, parameter names, and the circuit it builds on an example graph (a ring of 6 unless graph is given). | `recipe`, `graph?`, `p?` |
| `suite_create` | Freeze a suite of MaxCut instances from a spec {"suite": 1, "name", "graphs": {"kind": random_regular \| erdos_renyi \| ring \| line \| edges, "n": [sizes], ...}, "weights"?, "held_out"?}. | `spec` |
| `suite_list` | List the suites: stored ones and the built-in 3reg-small and 3reg-medium. | none |
| `suite_get` | Show a suite: its spec and each instance's size, edge count, optimum cut and split. | `name` |
| `candidate_add` | Enter a recipe in a project as a named candidate, with the candidate it varies (parent) and why it might do better (rationale). | `project`, `name`, `recipe`, `rationale`, `parent?`, `author?` |
| `evaluate` | Score a candidate on a suite split at p layers (a job: each instance is optimised from the protocol's seeded starts), then the reference QAOA in the same setting, and compare them instance by instance (mean d, its standard error, wins/ties/losses). | `project`, `candidate`, `suite`, `p`, `split?`, `protocol?`, `device?`, `timeout_s?` |
| `leaderboard` | The ranked table of a project's candidates in one setting (suite, split, p, protocol): mean and worst ratio, paired difference from the reference QAOA with its standard error, wins/ties/losses, parameters, two-qubit gates, status. | `project`, `suite`, `p`, `split?`, `protocol?` |
| `candidate_decide` | Record a keep or discard decision on a candidate, with the reason and the evaluation ids it rests on (the candidate's, and its reference's if you like). | `project`, `candidate`, `verdict`, `reason`, `evidence`, `author?` |
| `search_start` | Start an autonomous search run on a project: the AI proposes recipe variants, evaluates them on the suite's dev split, confirms on held_out and decides, round after round, until a cap, the stall rule (stall_rounds rounds in a row without a new keep) or a stop. | `project`, `goal?`, `suite?`, `p?`, `max_dollars?`, `max_hours?`, `max_rounds?`, `stall_rounds?`, `model?`, `effort?` |
| `search_status` | A search run's state: status, rounds, spend, caps left (dollars, hours, rounds), its round notes, the ranked tables of its setting (dev and held_out), the stop reason and final report, and how many of its decisions wait for the person's review. | `run?`, `project?` |
| `search_stop` | Stop a search run. | `run` |
| `search_review` | Review a search run's decisions. | `run`, `decision?`, `action?`, `reason?` |

An argument ending in `?` is optional.
<!-- tools:end -->

### What the main tools take and return

Tools: `info` (version, device, memory budget and its source, available methods),
`circuit_validate` and `circuit_describe` (OpenQASM 2/3 text or JSON `{num_qubits, ops: [{gate, qubits,
params}]}`; errors carry the QASM line or JSON op index), `plan` (the method and why, nothing
run), `run` (value, exactness, method, seconds, counts, `run_id` with `record=true`;
`sampled_expectation=true` estimates the observable from shots in rotated bases, with a
standard error, as hardware would), `sweep`
(one or two parameters over a grid, batched when it fits; above 400 points the reply lists the
lowest points instead of every value, and `record=true` stores the sweep as one run with its
values), `optimize` (BFGS on exact adjoint gradients, with random restarts), `baseline`
(exact classical references: MaxCut to 40 nodes, ground energy by Lanczos; given a stored
run it returns the approximation ratio or the energy above the ground state), and over the
experiment store
`runs_query`, `run_get`, `run_annotate` (notes, tags, derived_from) and `runs_compare`.

Projects gather runs under a goal: `project_create`, `project_list`, `project_note` (kind
`note`, `question` or `conclusion`) and `project_summary` (goal, run count, the lowest value per
observable with its exactness, the latest 10 runs, open questions and conclusions; under 8k
characters for 200 runs). `run`, `sweep` and `optimize` take `project=name`, which implies
`record=true`; an unknown project is created with an empty goal and the reply says so.

Tool errors read `[code] message` then `Next: what to do`. The codes are `circuit_invalid`,
`nothing_requested`, `observable_invalid`, `params_missing`, `method_unknown`,
`method_unsuitable`, `too_large`, `sweep_invalid`, `run_not_found`, `invalid_request`,
`invalid_arguments` (an argument of the wrong type or a required one missing) and
`timed_out` and `cancelled` (a job stopped by the person in the chat app).

`run` and `sweep` are jobs: one at a time on the GPU (others wait their turn, also across
processes: qtless-server and qtless-mcp share a lock file, `gpu.lock` in `QTLESS_HOME`), progress
reported to the client about twice a second, cancellable (the engine stops at its next gate
and its GPU memory is freed), and stopped after `timeout_s` (default 600 s). With
`record=true`, a run that times out or is cancelled is still stored, as exactness kind
`stopped` with its progress, and the error names that run. Plans that use or offer a
truncated MPS quote an estimated GPU time (within about 2x of measured), so a run that
cannot finish in time can be skipped before it starts.

## From another machine (streamable HTTP)

`qtless-mcp --http --host <address> --port 8770`
serves the same tools at `http://<address>:8770/mcp`. Every request needs `Authorization:
Bearer <token>`; the token is `QTLESS_MCP_TOKEN`, or else `$QTLESS_HOME/mcp-token`, created
(mode 0600) on the first start. Bind it to this machine's tailnet address (`tailscale ip -4`)
so only your tailnet reaches it; the token keeps out everything else on the tailnet. On the
server, `qtless-mcp --show-config --host <address> --port 8770` prints the client setup to
copy across:

```bash
claude mcp add --transport http qtless http://<address>:8770/mcp --header "Authorization: Bearer <token>"
```

One server process serves every client, so all of them share one GPU queue (with stdio, each
client starts its own server). Circuits given as `{"path": ...}` are read from the server's
working directory (or `QTLESS_CIRCUIT_ROOT`). A user systemd unit keeps it running, as for
the web app: `ExecStart=<qtless>/.venv/bin/qtless-mcp --http --host <address> --port 8770`.
In the container: `docker run -d --gpus all -p <address>:8770:8770 -e QTLESS_MCP_TOKEN=...
-v qtless-data:/data qtless qtless-mcp --http --host 0.0.0.0`.

The tools live in the `qtless/tools/` package: `core.py` holds the `registry` and the tool errors,
`circuits.py` circuit loading and the text diagram (it needs no `mcp`), `sim.py`, `projects.py` and
`search_tools.py` the tools. `qtless-mcp` serves that registry, and the web AI calls the same
functions in process with
`await registry.call(name, arguments, progress=...)`, which returns a `ToolResult` (`ok`,
`data`, or `error` as `[code] message / Next: step`).
