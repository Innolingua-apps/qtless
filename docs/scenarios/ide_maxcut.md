# Scenario: a MaxCut study built by the AI in the IDE

Driven by `bench/ide_ai_scenario.js` the way a person would: File → New notebook, the AI pane,
a model from the picker, Auto-apply on, the brief sent, then one follow-up per turn that applied
proposals (their reports go with it). Each pass ran on its own qtless-server (scratch store and
workspace; `ai.toml` with an `anthropic` and a `local` provider, a $1.00 daily cap) on
2026-10-12. The notebooks are `ide_maxcut_sonnet.ipynb` and `ide_maxcut_local.ipynb` here.

## Brief

> In this notebook, build a small QAOA MaxCut study on the 6-node ring graph (edges 0-1, 1-2,
> 2-3, 3-4, 4-5, 5-0) at p = 1: a circuit cell with the QAOA circuit, a run cell measuring the
> cost (the sum of Z_i Z_j over the edges), a sweep cell over gamma at a fixed beta, and a
> markdown cell with the conclusion: the best gamma, the expected cut there (cut = (6 - cost)/2),
> and how exact each number is.

## Results

| Pass | Model | Turns | Model calls | Tool calls (errors) | Time | Cost | Notebook |
|---|---|---|---|---|---|---|---|
| 1 | Claude Sonnet 5.5 (`anthropic`) | 2 | 4 | 3 (0) | 37 s | $0.098 | 5 cells, all asked for; right answer |
| 2 | qwen3-coder:30b (`local`, Ollama) | 3 | 35 | 32 (9) | 442 s | $0 | circuit + markdown only; wrong cut |
| 3 | Claude Sonnet 5.5, daily cap $0.01 | 1 | 0 | 0 | 1 s | $0 | refused before any call |

**Pass 1, Sonnet.** One turn built it: a `sweep` tool call over gamma (63 points, beta = π/8)
and a `baseline` (max cut 6, exhaustive), then one proposal of five ops: the opening circuit
cell edited to the best angles, a second circuit with `gamma` left symbolic for the sweep, a
run cell, a sweep cell and the conclusion. Auto-apply applied it and ran both cells (exact,
state vector: cost −2.99615 at gamma 1.16543). The follow-up turn checked the reports against
the conclusion and proposed nothing more. Conclusion: best gamma 1.165 on the grid, expected cut
4.498 (exact; the p = 1 ring value is 4.5), optimum 6, ratio ≥ 0.750, and a note that the
grid step bounds the gamma.

**Pass 2, local.** It took the opening Bell circuit for "the circuit in your editor", made a
project and a problem, then failed twice each on `recipe_validate` ("h takes no angle" for
`angle: null`) and `circuit_describe` (`graph: {edges, n}` → "n must be an integer") before
`{"family": "qaoa_maxcut", "graph": "ring", "n": 6}` worked. Four proposals with a run cell
carrying `params` were refused (`a run cell has no setting 'params'`); it settled for a circuit
cell and a markdown cell and did the numbers with the `run`, `sweep` and `optimize` tools
instead (optimum −3.0000 at gamma 1.1781, beta 0.3927, exact). Its conclusion gets the cut wrong
(≈ 3.00 instead of (6 − (−3))/2 = 4.5) although the brief gave the formula, and the turns
ended with `project_note` calls on a project it had not used.

**Pass 3, cap.** With the day's spend at $0.098 and the cap lowered to $0.01, the send ended at
once with `[budget] daily cap of $0.01 reached / Next: raise it in AI → Settings (or …ai.toml),
or wait until tomorrow`, no model call, turn cost null; the status bar read "cap reached".

## Friction

1. **A run cell cannot be given parameter values, and nothing says how symbols bind.** Values
   live in the circuit cell (`metadata.qtless.params`, its sliders, 0.5 by default), which a
   proposal cannot set. Sonnet worked around it with a second, hard-coded circuit ("I couldn't
   confirm a run cell can bind a symbol"); the local model retried `params` four times and gave
   up on the run and sweep cells. Fixed since: proposals set parameter values.
2. **The model does not know Auto-apply is on.** Sonnet's first answer said "Nothing is applied
   until you accept them in the page" while it had been applied and run. Fixed since: the model is told.
3. **Tool arguments a weaker model gets almost right are refused without a usable hint:**
   `angle: null` on `h` counts as an angle; `graph: {edges, n}` says "n must be an integer";
   an `edit` that repeats the cell's own `kind` is refused. Fixed since: these are accepted.
4. **The cap error's path does not wrap** in the AI pane: the `ai.toml` path runs past the
   edge. Fixed since: long error text wraps.
5. Not tool issues, noted only: the local model's cut arithmetic is wrong even with the formula
   given and exact inputs; it ran 23 model calls in its first turn; the opening Bell circuit of a
   new notebook distracted it (Sonnet replaced it, which is fine).
