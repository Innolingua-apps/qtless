# Scenario: ghz_chsh

Model: sonnet. Status: finished. 12 tool calls, 0 errors, 43 s, 13 turns, cost $0.11.

## Brief

I want to learn and verify entanglement with the qtless simulator tools.

1. Explain briefly what a GHZ state is, build a 3-qubit GHZ circuit and verify it by sampling.
2. Show a Bell (CHSH) inequality violation: prepare a Bell pair, choose the standard optimal
   measurement settings, and compute the CHSH value S. First get S exactly, then estimate it
   from 4000 shots per setting, and show it beats the classical limit of 2 and reaches
   2*sqrt(2) within shot noise.
3. Keep the runs that matter in the experiment store with notes saying what each shows, linked
   as a research thread, and finish with S (exact and sampled, with its uncertainty) and how
   exact each number is.

## Transcript

I'll start with the GHZ sampling run, the exact CHSH value, and the four CHSH settings. They don't depend on each other, so I'll run them together.

**→ run** `{"circuit": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[3];\nh q[0];\ncx q[0],q[1];\ncx q[1],q[2];", "shots": 4000, "observable": "Z0 Z1 + Z1 Z2", "seed": 1, "record": true}`

**→ run** `{"circuit": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\nh q[0];\ncx q[0],q[1];", "observable": "1.4142135623730951 Z0 Z1 + 1.4142135623730951 X0 X1", "record": true}`

**→ run** `{"circuit": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\nry(-0.7853981633974483) q[1];", "shots": 4000, "seed": 11, "record": true}`

← `{
  "expectation": 2.0,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (stabilizer tableau), no rounding (integer arithmetic); counts are 4000 samples and carry shot noise"
  },
  "method": "stabilizer",
 ... (973 chars)`

← `{
  "expectation": 2.8284271247461903,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (stabilizer tableau), no rounding (integer arithmetic)"
  },
  "method": "stabilizer",
  "seconds": 0.00641074893064796... (751 chars)`

**→ run** `{"circuit": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\nry(0.7853981633974483) q[1];", "shots": 4000, "seed": 12, "record": true}`

← `{
  "expectation": null,
  "exactness": {
    "kind": "sampled",
    "bound": null,
    "estimate": 0.007905694150420948,
    "confidence": null,
    "fidelity": 1.0,
    "notes": "4000 samples: each outcome frequency is within about 0.0079 of its probability (one standard error)"
  },
  "method": "... (1047 chars)`

← `{
  "expectation": null,
  "exactness": {
    "kind": "sampled",
    "bound": null,
    "estimate": 0.007905694150420948,
    "confidence": null,
    "fidelity": 1.0,
    "notes": "4000 samples: each outcome frequency is within about 0.0079 of its probability (one standard error)"
  },
  "method": "... (1049 chars)`

**→ run** `{"circuit": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\nry(-1.5707963267948966) q[0];\nry(-0.7853981633974483) q[1];", "shots": 4000, "seed": 13, "record": true}`

← `{
  "expectation": null,
  "exactness": {
    "kind": "sampled",
    "bound": null,
    "estimate": 0.007905694150420948,
    "confidence": null,
    "fidelity": 1.0,
    "notes": "4000 samples: each outcome frequency is within about 0.0079 of its probability (one standard error)"
  },
  "method": "... (1049 chars)`

**→ run** `{"circuit": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\nry(-1.5707963267948966) q[0];\nry(0.7853981633974483) q[1];", "shots": 4000, "seed": 14, "record": true}`

← `{
  "expectation": null,
  "exactness": {
    "kind": "sampled",
    "bound": null,
    "estimate": 0.007905694150420948,
    "confidence": null,
    "fidelity": 1.0,
    "notes": "4000 samples: each outcome frequency is within about 0.0079 of its probability (one standard error)"
  },
  "method": "... (1048 chars)`

All six runs are done. Now I'll annotate them and link them into one thread.

**→ run_annotate** `{"run_id": "6b3af8df2a4848f9bf40e652edce556d", "note": "3-qubit GHZ (H, CX01, CX12), 4000 shots: only 000 (1994) and 111 (2006) appear, ~50/50, no mixed outcomes. Exact <Z0Z1 + Z1Z2> = 2.0 (perfect correlation). Expectation is exact (stabilizer); counts carry shot noise.", "tags": ["entanglement", "... (306 chars)`

← `{
  "run_id": "6b3af8df2a4848f9bf40e652edce556d",
  "notes_added": 1,
  "tags": [
    "entanglement",
    "ghz"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "ca0776624cf74ee0907ea9d328aef631", "note": "Exact CHSH on Bell pair (|00>+|11>)/sqrt2. With A0=Z, A1=X, B0=(Z+X)/sqrt2, B1=(Z-X)/sqrt2, S = sqrt2*ZZ + sqrt2*XX = 2.8284271 = 2*sqrt2 (Tsirelson bound). Exact, no error.", "tags": ["entanglement", "chsh", "exact"], "derived_from": "6b3af8df... (326 chars)`

← `{
  "run_id": "ca0776624cf74ee0907ea9d328aef631",
  "notes_added": 1,
  "tags": [
    "chsh",
    "entanglement",
    "exact"
  ],
  "derived_from": "6b3af8df2a4848f9bf40e652edce556d"
}`

**→ run_annotate** `{"run_id": "02cfd3857e6046089b8711cccd18589d", "note": "CHSH setting A0B0 (Alice Z, Bob (Z+X)/sqrt2 via ry(-pi/4)). 4000 shots: same=3422, diff=578, E=+0.7110 (+-0.0111). Ideal cos(pi/4)=0.7071.", "tags": ["entanglement", "chsh", "sampled"], "derived_from": "ca0776624cf74ee0907ea9d328aef631"}`

← `{
  "run_id": "02cfd3857e6046089b8711cccd18589d",
  "notes_added": 1,
  "tags": [
    "chsh",
    "entanglement",
    "sampled"
  ],
  "derived_from": "ca0776624cf74ee0907ea9d328aef631"
}`

**→ run_annotate** `{"run_id": "84fae47f153345c8bba05ca4940cfb69", "note": "CHSH setting A0B1 (Alice Z, Bob (Z-X)/sqrt2 via ry(+pi/4)). 4000 shots: same=3412, diff=588, E=+0.7060 (+-0.0112). Ideal +0.7071.", "tags": ["entanglement", "chsh", "sampled"], "derived_from": "02cfd3857e6046089b8711cccd18589d"}`

← `{
  "run_id": "84fae47f153345c8bba05ca4940cfb69",
  "notes_added": 1,
  "tags": [
    "chsh",
    "entanglement",
    "sampled"
  ],
  "derived_from": "02cfd3857e6046089b8711cccd18589d"
}`

**→ run_annotate** `{"run_id": "cc1fc0e7586a478ca00a4743d334eb48", "note": "CHSH setting A1B0 (Alice X via ry(-pi/2), Bob (Z+X)/sqrt2). 4000 shots: same=3375, diff=625, E=+0.6875 (+-0.0115). Ideal +0.7071.", "tags": ["entanglement", "chsh", "sampled"], "derived_from": "84fae47f153345c8bba05ca4940cfb69"}`

← `{
  "run_id": "cc1fc0e7586a478ca00a4743d334eb48",
  "notes_added": 1,
  "tags": [
    "chsh",
    "entanglement",
    "sampled"
  ],
  "derived_from": "84fae47f153345c8bba05ca4940cfb69"
}`

**→ run_annotate** `{"run_id": "8976117617d244cc9c785eb1fe90f698", "note": "CHSH setting A1B1 (Alice X, Bob (Z-X)/sqrt2), enters S with minus sign. 4000 shots: same=595, diff=3405, E=-0.7025 (+-0.0112). Ideal -0.7071. Final: S = 0.7110+0.7060+0.6875+0.7025 = 2.807 +- 0.023 (1 sigma, shot noise): 35.8 sigma above classi... (445 chars)`

← `{
  "run_id": "8976117617d244cc9c785eb1fe90f698",
  "notes_added": 1,
  "tags": [
    "chsh",
    "entanglement",
    "final",
    "sampled"
  ],
  "derived_from": "cc1fc0e7586a478ca00a4743d334eb48"
}`

The GHZ state samples as expected, and the CHSH value is 2.807 ± 0.023 from 4000 shots per setting. That is above the classical limit of 2 and consistent with the exact value of 2√2 ≈ 2.828.

## 1. GHZ state

A GHZ state is the n-qubit entangled state (|00…0⟩ + |11…1⟩)/√2. Measuring any one qubit fixes all the others. Each qubit alone looks random, but the qubits always agree.

I built the 3-qubit version with `h q0; cx q0,q1; cx q1,q2` and took 4000 shots.
- **Counts:** 000 appeared 1994 times and 111 appeared 2006 times. No mixed outcomes appeared, and the split is about 50/50.
- **Exact check:** ⟨Z0Z1 + Z1Z2⟩ = 2.0, which means the qubits are perfectly correlated.

## 2. CHSH violation

I used the Bell pair (|00⟩ + |11⟩)/√2 with these settings:
- **Alice:** A0 = Z and A1 = X.
- **Bob:** B0 = (Z+X)/√2 and B1 = (Z−X)/√2. I measured these by applying `ry(∓π/4)` to Bob's qubit and then measuring Z.
- **Definition:** S = E(A0B0) + E(A0B1) + E(A1B0) − E(A1B1).

**Exact:** S = √2·ZZ + √2·XX = **2.82843 = 2√2**, the quantum maximum (Tsirelson bound).

**Sampled, 4000 shots per setting:**

| Setting | Same-outcome shots | Different-outcome shots | E | Ideal |
|---|---|---|---|---|
| A0B0 | 3422 | 578 | +0.7110 | +0.7071 |
| A0B1 | 3412 | 588 | +0.7060 | +0.7071 |
| A1B0 | 3375 | 625 | +0.6875 | +0.7071 |
| A1B1 | 595 | 3405 | −0.7025 | −0.7071 |

E is (same − different)/4000, and each E has a standard error of about 0.011.

**S = 2.807 ± 0.023 (1σ)**
- It is 0.807 above 2, which is about 36σ, so the classical limit is clearly broken.
- It is 0.021 below 2√2, which is 0.9σ, so it matches the quantum maximum within shot noise.

## 3. Experiment store

The six runs form one thread, in this order, each with a note and tags:

| Run | ID | Exactness |
|---|---|---|
| GHZ | `6b3af8df…` | Expectation is exact (stabilizer). The counts are sampled. |
| Exact CHSH | `ca077662…` | Exact, with no error (stabilizer). |
| A0B0 | `02cfd385…` | Sampled, standard error 0.0079 per outcome frequency. |
| A0B1 | `84fae47f…` | Sampled, same standard error. |
| A1B0 | `cc1fc0e7…` | Sampled, same standard error. |
| A1B1 | `89761176…` | Sampled, same standard error. It carries the final S note. |

- **Exact numbers:** The exact S of 2√2 and the GHZ ⟨ZZ⟩ of 2.0 have no error.
- **Sampled numbers:** The correlators and S are shot-noise estimates. The ±0.023 is my own error propagation, (1−E²)/N summed over the four settings. The simulator reports only the per-outcome standard error. Quadrupling the shots would halve it.
- **Thread link:** The GHZ run is the root of the thread. It isn't a real dependency of the CHSH runs, only a way to keep all the runs in one thread.

