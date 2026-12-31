# Scenario: qaoa_maxcut

Model: sonnet. Status: finished. 21 tool calls, 0 errors, 206 s, 22 turns, cost $0.43.

## Brief

Research task: QAOA for MaxCut on this 12-node 3-regular graph, edges [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]].
The cost to minimise is the sum of Z_i Z_j over the edges (cut size = (18 - cost)/2).

1. At p=1, map the energy landscape over gamma and beta and find the best angles.
2. Optimise the angles properly (not only on a grid), then go to p=2 and p=3, starting from
   sensible initial angles.
3. Compare p=1, 2, 3: best expected cut and approximation ratio (find the true MaxCut value if
   you can), and keep the results and your reasoning in the experiment store with notes and
   a research thread.
Report what you found and anything about the tools that slowed you down.

## Transcript

**→ info** `{}`

**→ circuit_describe** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 1}}`

← `{
  "qtless": "0.1.0",
  "device": {
    "name": "NVIDIA GB10",
    "is_gpu": true,
    "unified_memory": true,
    "memory_bytes": 66424520704
  },
  "budget": "61.9 GB (69.9 GB available from MemAvailable, 8.0 GB reserved for other processes)",
  "backends": {
    "stabilizer": "Clifford circuits,... (954 chars)`

← `{
  "num_qubits": 12,
  "num_ops": 42,
  "depth": 13,
  "gates": {
    "h": 12,
    "rzz": 18,
    "rx": 12
  },
  "two_qubit_gates": 18,
  "clifford": false,
  "parameters": [
    "gamma",
    "beta"
  ],
  "diagram": "q0 : ─H─RZZ(2*gamma)─RZZ(2*gamma)─RZZ(2*gamma)──RX(2*beta)──────────────────────... (3281 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 1}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (534 chars)`

← `Error: result (118,556 characters across 3,643 lines) exceeds maximum allowed tokens. Output has been saved to <a file>
Format: Plain text
- For ... (1242 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 1}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (534 chars)`

← `{
  "axes": [
    {
      "param": "gamma",
      "values": [
        0.0,
        0.2855993318181818,
        0.5711986636363636,
        0.8567979954545455,
        1.1423973272727272,
        1.427996659090909,
        1.713595990909091,
        1.9991953227272727,
        2.2847946545454545,
   ... (11313 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 1}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (504 chars)`

← `{
  "axes": [
    {
      "param": "gamma",
      "values": [
        0.2,
        0.225,
        0.25,
        0.275,
        0.30000000000000004,
        0.325,
        0.35000000000000003,
        0.375,
        0.4
      ]
    },
    {
      "param": "beta",
      "values": [
        1.0,
      ... (3055 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 1}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (510 chars)`

← `{
  "axes": [
    {
      "param": "gamma",
      "values": [
        0.28,
        0.28500000000000003,
        0.29000000000000004,
        0.29500000000000004,
        0.30000000000000004,
        0.305,
        0.31,
        0.315,
        0.32
      ]
    },
    {
      "param": "beta",
      "... (3104 chars)`

Status: the p=1 landscape is mapped and refined. Best so far is cost ≈ −6.927 at γ≈0.31, β≈1.175. Next I'll record that point as a run, then start the p=2 optimisation.

**→ run** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 1}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (435 chars)`

← `{
  "expectation": -6.927248564790062,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (full state vector), up to complex64 rounding"
  },
  "method": "statevector",
  "seconds": 0.019711113069206476,
  "ru... (668 chars)`

**→ run_annotate** `{"run_id": "7df230e8f2974b358612673a44a8fd94", "note": "p=1 optimum from coarse 12x12 sweep (min -6.82 near gamma 0.286, beta 1.14), then 9x9 and 9x9 zoom sweeps. Best <C> = -6.9272 at gamma=0.31, beta=1.175 (cut \u2248 12.96). Landscape has period pi in gamma/beta and sign symmetry, so only one bas... (340 chars)`

← `{
  "run_id": "7df230e8f2974b358612673a44a8fd94",
  "notes_added": 1,
  "tags": [
    "optimum",
    "p1"
  ],
  "derived_from": null
}`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 2}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (550 chars)`

← `{
  "axes": [
    {
      "param": "gamma1",
      "values": [
        0.1,
        0.15000000000000002,
        0.2,
        0.25,
        0.30000000000000004,
        0.35,
        0.4,
        0.45000000000000007,
        0.5
      ]
    },
    {
      "param": "gamma2",
      "values": [
       ... (3131 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 2}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (550 chars)`

← `{
  "axes": [
    {
      "param": "beta1",
      "values": [
        0.8,
        0.875,
        0.95,
        1.025,
        1.1,
        1.1749999999999998,
        1.25,
        1.325,
        1.4
      ]
    },
    {
      "param": "beta2",
      "values": [
        1.0,
        1.06875,
      ... (3080 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 2}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (554 chars)`

← `{
  "axes": [
    {
      "param": "gamma1",
      "values": [
        0.15,
        0.175,
        0.19999999999999998,
        0.22499999999999998,
        0.25,
        0.27499999999999997,
        0.3,
        0.32499999999999996,
        0.35
      ]
    },
    {
      "param": "gamma2",
      ... (3108 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 2}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (553 chars)`

← `{
  "axes": [
    {
      "param": "beta1",
      "values": [
        0.95,
        0.975,
        1.0,
        1.025,
        1.0499999999999998,
        1.075,
        1.0999999999999999,
        1.125,
        1.15
      ]
    },
    {
      "param": "beta2",
      "values": [
        1.2,
      ... (3114 chars)`

Status: p=2 coordinate descent is at about −8.843 (γ≈0.25/0.44, β≈1.05/1.325). I'm doing one more γ pass, then recording it.

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 2}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (552 chars)`

← `{
  "axes": [
    {
      "param": "gamma1",
      "values": [
        0.2,
        0.21250000000000002,
        0.225,
        0.2375,
        0.25,
        0.2625,
        0.275,
        0.2875,
        0.3
      ]
    },
    {
      "param": "gamma2",
      "values": [
        0.38,
        0.395... (3065 chars)`

**→ run** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 2}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (467 chars)`

← `{
  "expectation": -8.845631761904825,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (full state vector), up to complex64 rounding"
  },
  "method": "statevector",
  "seconds": 0.022221160819754004,
  "ru... (668 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 3}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (577 chars)`

← `{
  "axes": [
    {
      "param": "gamma1",
      "values": [
        0.1,
        0.15000000000000002,
        0.2,
        0.25,
        0.30000000000000004,
        0.3500000000000001,
        0.4
      ]
    },
    {
      "param": "gamma3",
      "values": [
        0.4,
        0.45,
        ... (2612 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 3}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (579 chars)`

← `{
  "axes": [
    {
      "param": "beta1",
      "values": [
        0.8,
        0.8500000000000001,
        0.9,
        0.95,
        1.0,
        1.05,
        1.1,
        1.15,
        1.2
      ]
    },
    {
      "param": "beta3",
      "values": [
        1.2,
        1.25,
        1.3,
 ... (2819 chars)`

Now γ2 vs β2 at the new point.

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 3}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (580 chars)`

← `{
  "axes": [
    {
      "param": "gamma2",
      "values": [
        0.25,
        0.2875,
        0.325,
        0.36250000000000004,
        0.4,
        0.4375,
        0.47500000000000003,
        0.5125000000000001,
        0.55
      ]
    },
    {
      "param": "beta2",
      "values": [
 ... (3131 chars)`

**→ sweep** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 3}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (584 chars)`

← `{
  "axes": [
    {
      "param": "gamma1",
      "values": [
        0.16,
        0.17250000000000001,
        0.185,
        0.1975,
        0.21000000000000002,
        0.2225,
        0.23500000000000001,
        0.2475,
        0.26
      ]
    },
    {
      "param": "gamma3",
      "values"... (3174 chars)`

**→ run** `{"circuit": {"family": "qaoa_maxcut", "edges": [[0, 1], [0, 5], [0, 9], [1, 2], [1, 7], [2, 3], [2, 10], [3, 4], [3, 8], [4, 5], [4, 11], [5, 6], [6, 7], [6, 10], [7, 8], [8, 9], [9, 11], [10, 11]], "layers": 3}, "observable": "Z0 Z1 + Z0 Z5 + Z0 Z9 + Z1 Z2 + Z1 Z7 + Z2 Z3 + Z2 Z10 + Z3 Z4 + Z3 Z8 +... (524 chars)`

← `{
  "expectation": -10.022587660286213,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (full state vector), up to complex64 rounding; counts are 20000 samples and carry shot noise"
  },
  "method": "statev... (3687 chars)`

**→ run_annotate** `{"run_id": "37282905a299438ab3f37aa497156eb6", "note": "p=2 optimum by alternating 2D sweeps (gamma1,gamma2 / beta1,beta2, 4 rounds, converged). Start: gamma=(0.2,0.4)-ish ramp, beta=(1.05,1.3) (beta ramps toward pi/2 as gamma ramps up; in this tool's convention p=1 beta 1.175 \u2261 -0.40 mod pi/2)... (568 chars)`

← `{
  "run_id": "37282905a299438ab3f37aa497156eb6",
  "notes_added": 1,
  "tags": [
    "optimum",
    "p2"
  ],
  "derived_from": "7df230e8f2974b358612673a44a8fd94"
}`

**→ run_annotate** `{"run_id": "cebdefe7bacb409694f568be6bb8fc39", "note": "p=3 optimum, same alternating-sweep method, started from ramp extrapolated from p=2: gamma=(0.2,0.4,0.5), beta=(1.0,1.2,1.38). <C>=-10.0226 at gamma=(0.21,0.40,0.515), beta=(1.05,1.20,1.35); cut 14.01, ratio 0.876. MaxCut=16 (cost -14): sampled... (623 chars)`

← `{
  "run_id": "cebdefe7bacb409694f568be6bb8fc39",
  "notes_added": 1,
  "tags": [
    "maxcut-found",
    "optimum",
    "p3"
  ],
  "derived_from": "37282905a299438ab3f37aa497156eb6"
}`

MaxCut for this graph is 16 (cost −14), and QAOA reaches expected cuts of 12.96, 13.42 and 14.01 at p=1, 2 and 3. All numbers are exact statevector values.

| p | best ⟨cost⟩ | expected cut | ratio to 16 | optimal angles (γ; β) |
|---|---|---|---|---|
| 1 | −6.9272 | 12.96 | 0.810 | γ=0.31; β=1.175 |
| 2 | −8.8456 | 13.42 | 0.839 | γ=(0.25, 0.44); β=(1.06, 1.33) |
| 3 | −10.0226 | 14.01 | 0.876 | γ=(0.21, 0.40, 0.515); β=(1.05, 1.20, 1.35) |

**True MaxCut.**
- **Lower bound:** the most frequent bitstring in the p=3 samples, `010101010110`, cuts 16 of the 18 edges. The two uncut edges are 1-7 and 4-11.
- **Upper bound:** the graph has two edge-disjoint odd cycles, 4-11-10-2-3 and 7-1-0-5-6. Each forces at least one uncut edge, so no cut can exceed 16.
- **Sampling:** at p=3, about 8.6% of 20,000 shots hit that optimal cut, and about 8.4% hit its complement.

**p=1 landscape.**
- **Search:** I ran a coarse 12×12 grid over [0, π]², then two zoomed 9×9 grids.
- **Symmetry:** the landscape repeats with period π in both angles and flips sign under angle reversal, so there is one useful basin.
- **Convention:** the circuit uses RZZ(2γ) and RX(2β). Cost is minimised near β≈1.175, which is the same as β≈−0.40 mod π/2.

**p=2 and p=3 optimisation.**
- **Starting angles:** I started from ramps, with γ rising and β moving toward π/2 across layers (γ=(0.2, 0.4), β=(1.05, 1.3) at p=2). For p=3 I extrapolated the p=2 optimum.
- **Method:** I alternated 2D sweeps over pairs of parameters (γ-pair, β-pair, repeated) until the best value stopped moving.
- **Accuracy:** I can't claim these are the exact optima. The β directions form a diagonal ridge, so p=2 and p=3 may each be off by a few thousandths in cost.

The best-cut fraction rises by about 0.03 per layer, which is plausible for this size of graph. I have not tried p=4.

**Experiment store.** The p=1, p=2 and p=3 optima are recorded as a derived_from chain, with notes and tags (`p1`, `p2`, `p3`, `optimum`, `maxcut-found`):
- p=1: `7df230e8f2974b358612673a44a8fd94`
- p=2: `37282905a299438ab3f37aa497156eb6`
- p=3: `cebdefe7bacb409694f568be6bb8fc39`

The p=3 note holds the MaxCut argument. The coarse p=1 sweep also left 144 untagged run records (the first id is `d4f2928641d7471bbd53761c06476e7c`).

**What slowed me down.**
- **No optimiser:** the only way to optimise was hand-driven 2D sweeps, which took about 10 calls for p=2 and p=3 together. A built-in optimiser (gradient or COBYLA, with a start point) would replace nearly all of them.
- **Oversized output:** my first 41×41 sweep returned about 118k characters and was rejected. Its output went to a file I had no way to read, so I redid it at 12×12. A summary-only or top-k option would help.
- **Record clutter:** `record=true` on a sweep stores one run per grid point (144 records here), and the response lists all their ids. A single sweep-level record would be better.
- **No MaxCut tool:** there is no exact MaxCut or ground-state tool, so I found the value by sampling plus a hand-derived upper bound.

