# Scenario: kicked_ising_127

Model: sonnet. Status: finished. 38 tool calls, 2 errors, 2441 s, 39 turns, cost $0.29.

## Brief

Scale-and-trust task: the IBM "utility" kicked Ising experiment on the 127-qubit heavy-hex
lattice (rx(theta_h) on every qubit, then rzz(-pi/2) on every edge, per step).

1. Compute <Z62> after 5 steps for theta_h in {0.2, 0.4, 0.6, 0.8, 1.0, pi/2}.
2. Then go to 20 steps for theta_h = 0.2 and 0.4 (or as many steps as the tools can do
   honestly).
3. For every number, say exactly how far it could be from the true value, and test that claim
   by tightening the truncation and seeing whether the value moves. Keep the runs in the
   experiment store with notes and a thread.
Report a table of values with their exactness, and anything about the tools that got in the way.

## Transcript

**→ info** `{}`

**→ plan** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.2}, "observable": "Z62"}`

← `{
  "qtless": "0.1.0",
  "device": {
    "name": "NVIDIA GB10",
    "is_gpu": true,
    "unified_memory": true,
    "memory_bytes": 66440769536
  },
  "budget": "61.9 GB (69.9 GB available from MemAvailable, 8.0 GB reserved for other processes)",
  "backends": {
    "stabilizer": "Clifford circuits,... (954 chars)`

← `{
  "method": "lightcone",
  "exact": true,
  "memory_bytes": 4194304,
  "device": "NVIDIA GB10",
  "budget": "61.8 GB (69.8 GB available from MemAvailable, 8.0 GB reserved for other processes)",
  "reason": "each observable term only depends on <= 19 qubits (its backward light cone), small enough f... (946 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.2}, "observable": "Z62", "record": true}`

← `{
  "expectation": 0.9810779668384817,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (light-cone slices), up to complex64 rounding"
  },
  "method": "lightcone",
  "seconds": 0.20693762903101742,
  "run_i... (859 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.4}, "observable": "Z62", "record": true}`

← `{
  "expectation": 0.9187855501518073,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (light-cone slices), up to complex64 rounding"
  },
  "method": "lightcone",
  "seconds": 0.058793978998437524,
  "run_... (860 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.6}, "observable": "Z62", "record": true}`

← `{
  "expectation": 0.7608595290126741,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (light-cone slices), up to complex64 rounding"
  },
  "method": "lightcone",
  "seconds": 0.028408543905243278,
  "run_... (860 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.8}, "observable": "Z62", "record": true}`

← `{
  "expectation": 0.4981646472945237,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (light-cone slices), up to complex64 rounding"
  },
  "method": "lightcone",
  "seconds": 0.05495035811327398,
  "run_i... (859 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 1}, "observable": "Z62", "record": true}`

← `{
  "expectation": 0.21553537821884758,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (light-cone slices), up to complex64 rounding"
  },
  "method": "lightcone",
  "seconds": 0.0818773889914155,
  "run_i... (859 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 1.5707963267948966}, "observable": "Z62", "record": true}`

← `{
  "expectation": 0.0,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (stabilizer tableau), no rounding (integer arithmetic)"
  },
  "method": "stabilizer",
  "seconds": 0.04478793288581073,
  "run_id": "... (775 chars)`

**→ plan** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.2}, "observable": "Z62"}`

← `{
  "method": "pauliprop",
  "exact": false,
  "memory_bytes": 0,
  "device": "cpu",
  "budget": "61.7 GB (69.7 GB available from MemAvailable, 8.0 GB reserved for other processes)",
  "reason": "wide, entangled circuit and only expectation values requested: Pauli propagation with coefficient trunca... (1345 chars)`

**→ plan** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 10, "theta_h": 0.2}, "observable": "Z62"}`

← `{
  "method": "pauliprop",
  "exact": false,
  "memory_bytes": 0,
  "device": "cpu",
  "budget": "61.7 GB (69.7 GB available from MemAvailable, 8.0 GB reserved for other processes)",
  "reason": "wide, entangled circuit and only expectation values requested: Pauli propagation with coefficient trunca... (1341 chars)`

Run 20 steps with pauliprop at several truncations, and cross-check with MPS.

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.2}, "observable": "Z62", "method": "pauliprop", "min_coeff": 0.0001, "record": true}`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.2}, "observable": "Z62", "method": "pauliprop", "min_coeff": 1e-05, "record": true}`

← `{
  "expectation": 0.9782180572112734,
  "exactness": {
    "kind": "bounded",
    "bound": 1.9782180572112735,
    "estimate": 0.010287312977361024,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 2 (rigorous: from the droppe... (1851 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.4}, "observable": "Z62", "method": "pauliprop", "min_coeff": 0.0001, "record": true}`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.4}, "observable": "Z62", "method": "pauliprop", "min_coeff": 1e-05, "record": true}`

← `{
  "expectation": 0.9789080076958456,
  "exactness": {
    "kind": "bounded",
    "bound": 1.9037394072144318,
    "estimate": 0.003198866239872921,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 1.9 (rigorous: from the drop... (1863 chars)`

← `{
  "expectation": 0.8354560580881992,
  "exactness": {
    "kind": "bounded",
    "bound": 1.8354560580881993,
    "estimate": 0.09458273823334085,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 1.8 (rigorous: from the dropp... (1859 chars)`

← `{
  "expectation": 0.8351929348870453,
  "exactness": {
    "kind": "bounded",
    "bound": 1.8351929348870453,
    "estimate": 0.04991586243925583,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 1.8 (rigorous: from the dropp... (1856 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.2}, "observable": "Z62", "method": "pauliprop", "min_coeff": 1e-06, "record": true, "timeout_s": 900}`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.2}, "observable": "Z62", "method": "mps", "max_bond": 256, "record": true, "timeout_s": 900}`

← `{
  "expectation": 0.9786251555645784,
  "exactness": {
    "kind": "bounded",
    "bound": 1.9587244797594288,
    "estimate": 0.0010207785183958512,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 2 (rigorous: from the dropp... (1854 chars)`

**error** ← `Error executing tool run: [timed_out] stopped after the 900 s timeout
Next: raise timeout_s, or make the job cheaper: plan shows the method and its cost (an observable instead of shots, fewer points, a larger min_coeff or a smaller max_bond)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.2}, "observable": "Z62", "method": "pauliprop", "min_coeff": 1e-07, "record": true, "timeout_s": 1200}`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.4}, "observable": "Z62", "method": "pauliprop", "min_coeff": 1e-06, "record": true, "timeout_s": 1200}`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 20, "theta_h": 0.2}, "observable": "Z62", "method": "mps", "max_bond": 64, "record": true, "timeout_s": 900}`

← `{
  "expectation": 0.9785616502391682,
  "exactness": {
    "kind": "bounded",
    "bound": 1.693103490243066,
    "estimate": 0.00030147155172049534,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 1.7 (rigorous: from the dro... (1864 chars)`

← `{
  "expectation": 0.8381837856095417,
  "exactness": {
    "kind": "bounded",
    "bound": 1.8381837856095418,
    "estimate": 0.03566510541729943,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 1.8 (rigorous: from the dropp... (1857 chars)`

**error** ← `Error executing tool run: [timed_out] stopped after the 900 s timeout
Next: raise timeout_s, or make the job cheaper: plan shows the method and its cost (an observable instead of shots, fewer points, a larger min_coeff or a smaller max_bond)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.4}, "observable": "Z62", "method": "pauliprop", "min_coeff": 0.0001, "record": true}`

← `{
  "expectation": 0.9183962604532919,
  "exactness": {
    "kind": "bounded",
    "bound": 0.40438206643370006,
    "estimate": 0.005369532864730211,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 0.4 (rigorous: from the dro... (1240 chars)`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.4}, "observable": "Z62", "method": "pauliprop", "min_coeff": 1e-06, "record": true}`

**→ run** `{"circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 5, "theta_h": 0.8}, "observable": "Z62", "method": "pauliprop", "min_coeff": 1e-06, "record": true}`

← `{
  "expectation": 0.9187736534201427,
  "exactness": {
    "kind": "bounded",
    "bound": 0.06869169646512553,
    "estimate": 0.00023230001432695996,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "Pauli propagation dropped small terms; the true value is within 0.069 (rigorous: from the... (1246 chars)`

← `{
  "expectation": 0.4981648550453966,
  "exactness": {
    "kind": "exact",
    "bound": 0.0,
    "estimate": null,
    "confidence": 1.0,
    "fidelity": 1.0,
    "notes": "exact (Pauli propagation with no dropped terms), up to float64 rounding"
  },
  "method": "pauliprop",
  "seconds": 0.6384767... (791 chars)`

**→ run_annotate** `{"run_id": "6b2dceae543a49a1a45e1fac540254d7", "note": "5 steps, theta_h=0.2, Z62. Exact lightcone (19-qubit cone), float32 so ~1e-6 rounding only. Thread: 5-step exact baseline.", "tags": ["kicked-ising", "heavy-hex", "5step", "exact"]}`

← `{
  "run_id": "6b2dceae543a49a1a45e1fac540254d7",
  "notes_added": 1,
  "tags": [
    "5step",
    "exact",
    "heavy-hex",
    "kicked-ising"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "3354fcbd785b445a8408116f59501cc6", "note": "5 steps, theta_h=0.4. Exact lightcone. Pauliprop cross-checks: ccc3e0f4 (1e-4), 76e04c7c (1e-6).", "tags": ["kicked-ising", "heavy-hex", "5step", "exact"]}`

← `{
  "run_id": "3354fcbd785b445a8408116f59501cc6",
  "notes_added": 1,
  "tags": [
    "5step",
    "exact",
    "heavy-hex",
    "kicked-ising"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "8dcd2a1fc27f405da02e1ac8fde2e50b", "note": "5 steps, theta_h=0.6. Exact lightcone.", "tags": ["kicked-ising", "heavy-hex", "5step", "exact"]}`

← `{
  "run_id": "8dcd2a1fc27f405da02e1ac8fde2e50b",
  "notes_added": 1,
  "tags": [
    "5step",
    "exact",
    "heavy-hex",
    "kicked-ising"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "967a422ff9644cbfa5cd47ac4522f1cb", "note": "5 steps, theta_h=0.8. Exact lightcone (float32). Independent float64 pauliprop with zero dropped terms (bf5d7c1b) gives 0.49816486 vs 0.49816465 here: difference 2e-7 = complex64 rounding.", "tags": ["kicked-ising", "heavy-hex", "5step", "exact... (303 chars)`

← `{
  "run_id": "967a422ff9644cbfa5cd47ac4522f1cb",
  "notes_added": 1,
  "tags": [
    "5step",
    "exact",
    "heavy-hex",
    "kicked-ising"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "6fc581a60227460ea9ce5075ff4199d8", "note": "5 steps, theta_h=1.0. Exact lightcone.", "tags": ["kicked-ising", "heavy-hex", "5step", "exact"]}`

← `{
  "run_id": "6fc581a60227460ea9ce5075ff4199d8",
  "notes_added": 1,
  "tags": [
    "5step",
    "exact",
    "heavy-hex",
    "kicked-ising"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "2030e9474cc846f69d70502dc43c3b8c", "note": "5 steps, theta_h=pi/2: circuit is Clifford, stabilizer tableau, exact integer arithmetic, value 0.", "tags": ["kicked-ising", "heavy-hex", "5step", "exact", "clifford"]}`

← `{
  "run_id": "2030e9474cc846f69d70502dc43c3b8c",
  "notes_added": 1,
  "tags": [
    "5step",
    "clifford",
    "exact",
    "heavy-hex",
    "kicked-ising"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "ccc3e0f43b894ef8b31a9f29f8ac9d0b", "note": "Method validation: pauliprop min_coeff 1e-4 on the 5-step theta=0.4 case. Value 0.91840 vs exact 0.91879: true error 3.9e-4; reported estimate 5.4e-3 (conservative), rigorous bound 0.40 (holds, loose).", "tags": ["validation", "pauliprop"], "de... (348 chars)`

← `{
  "run_id": "ccc3e0f43b894ef8b31a9f29f8ac9d0b",
  "notes_added": 1,
  "tags": [
    "pauliprop",
    "validation"
  ],
  "derived_from": "3354fcbd785b445a8408116f59501cc6"
}`

**→ run_annotate** `{"run_id": "0d9734490e794353a94719d0028f6718", "note": "20 steps, theta=0.2, pauliprop min_coeff 1e-4: 0.97822. Rigorous bound 1.98 is vacuous (>range of Z). Only the L2 estimate (0.0103) is informative, and it is not guaranteed. Start of convergence thread.", "tags": ["kicked-ising", "heavy-hex", "... (336 chars)`

← `{
  "run_id": "0d9734490e794353a94719d0028f6718",
  "notes_added": 1,
  "tags": [
    "20step",
    "convergence",
    "heavy-hex",
    "kicked-ising",
    "theta0.2"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "8f99a88d0e2647e5a2a45b556d69372d", "note": "theta=0.2, 20 steps, min_coeff 1e-5: 0.97891 (moved +6.9e-4 from 1e-4 run). Estimate 3.2e-3. Rigorous bound 1.90 vacuous.", "tags": ["20step", "theta0.2", "convergence"], "derived_from": "0d9734490e794353a94719d0028f6718"}`

← `{
  "run_id": "8f99a88d0e2647e5a2a45b556d69372d",
  "notes_added": 1,
  "tags": [
    "20step",
    "convergence",
    "theta0.2"
  ],
  "derived_from": "0d9734490e794353a94719d0028f6718"
}`

**→ run_annotate** `{"run_id": "730dd1a8710b459f9c088a1aa6eff06b", "note": "theta=0.2, 20 steps, min_coeff 1e-6: 0.97863 (moved -2.8e-4). Estimate 1.0e-3. Bound 1.96 vacuous. Non-monotone, as expected for truncation.", "tags": ["20step", "theta0.2", "convergence"], "derived_from": "8f99a88d0e2647e5a2a45b556d69372d"}`

← `{
  "run_id": "730dd1a8710b459f9c088a1aa6eff06b",
  "notes_added": 1,
  "tags": [
    "20step",
    "convergence",
    "theta0.2"
  ],
  "derived_from": "8f99a88d0e2647e5a2a45b556d69372d"
}`

**→ run_annotate** `{"run_id": "50f732907d4d417d933fe88904fdc0f4", "note": "theta=0.2, 20 steps, min_coeff 1e-7: 0.97856 (moved -6.4e-5; 1.9M peak terms). Estimate 3.0e-4. Rigorous bound 1.69 still vacuous. Best value; empirical convergence ~ shrinking by 4x per decade, consistent with the estimates.", "tags": ["20step... (382 chars)`

← `{
  "run_id": "50f732907d4d417d933fe88904fdc0f4",
  "notes_added": 1,
  "tags": [
    "20step",
    "convergence",
    "theta0.2"
  ],
  "derived_from": "730dd1a8710b459f9c088a1aa6eff06b"
}`

**→ run_annotate** `{"run_id": "6bce680222874f49a298d170c8b2c61f", "note": "theta=0.4, 20 steps, min_coeff 1e-4: 0.83546, estimate 0.095, bound 1.84 vacuous.", "tags": ["20step", "theta0.4", "convergence"]}`

← `{
  "run_id": "6bce680222874f49a298d170c8b2c61f",
  "notes_added": 1,
  "tags": [
    "20step",
    "convergence",
    "theta0.4"
  ],
  "derived_from": null
}`

**→ run_annotate** `{"run_id": "76e04c7cf2d54d9085842c1d6421c53a", "note": "Method validation, 5-step theta=0.4, min_coeff 1e-6: 0.9187737 vs exact 0.9187855: true error 1.2e-5; estimate 2.3e-4; rigorous bound 0.069 (holds).", "tags": ["validation", "pauliprop"], "derived_from": "3354fcbd785b445a8408116f59501cc6"}`

← `{
  "run_id": "76e04c7cf2d54d9085842c1d6421c53a",
  "notes_added": 1,
  "tags": [
    "pauliprop",
    "validation"
  ],
  "derived_from": "3354fcbd785b445a8408116f59501cc6"
}`

**→ run_annotate** `{"run_id": "bf5d7c1b8d034d2f9eaf3b5c698ee64d", "note": "Independent float64 check of the 5-step theta=0.8 lightcone number; agrees to 2e-7.", "tags": ["validation", "pauliprop"], "derived_from": "967a422ff9644cbfa5cd47ac4522f1cb"}`

← `{
  "run_id": "bf5d7c1b8d034d2f9eaf3b5c698ee64d",
  "notes_added": 1,
  "tags": [
    "pauliprop",
    "validation"
  ],
  "derived_from": "967a422ff9644cbfa5cd47ac4522f1cb"
}`

Status: the runs are done. I'm adding notes to the last two θ=0.4 runs in the store, then I'll write up the table.

**→ run_annotate** `{"run_id": "4afcec902436452ba5a462cc2cf3f952", "note": "theta=0.4, 20 steps, min_coeff 1e-5: 0.83519 (moved -2.6e-4 from 1e-4). Estimate 0.050, bound 1.84 vacuous. 1.27M peak terms.", "tags": ["20step", "theta0.4", "convergence"], "derived_from": "6bce680222874f49a298d170c8b2c61f"}`

← `{
  "run_id": "4afcec902436452ba5a462cc2cf3f952",
  "notes_added": 1,
  "tags": [
    "20step",
    "convergence",
    "theta0.4"
  ],
  "derived_from": "6bce680222874f49a298d170c8b2c61f"
}`

**→ run_annotate** `{"run_id": "70c918691e6041388fcb8a1f4f4fad9c", "note": "theta=0.4, 20 steps, min_coeff 1e-6: 0.83818 (moved +3.0e-3). Estimate 0.036 (shrinks slowly). Peak terms is exactly 5,000,000, which looks like an internal cap, so this run may not be a clean min_coeff truncation. Not converged; 461 s. Treat a... (457 chars)`

← `{
  "run_id": "70c918691e6041388fcb8a1f4f4fad9c",
  "notes_added": 1,
  "tags": [
    "20step",
    "convergence",
    "possible-term-cap",
    "theta0.4"
  ],
  "derived_from": "4afcec902436452ba5a462cc2cf3f952"
}`

## Results: ⟨Z62⟩ on the 127-qubit heavy-hex kicked Ising circuit

### 5 steps: exact
| θ_h | ⟨Z62⟩ | Exactness | Method |
|---|---|---|---|
| 0.2 | 0.981078 | exact | lightcone (19-qubit cone) |
| 0.4 | 0.918786 | exact | lightcone |
| 0.6 | 0.760860 | exact | lightcone |
| 0.8 | 0.498165 | exact | lightcone |
| 1.0 | 0.215535 | exact | lightcone |
| π/2 | 0 | exact | stabilizer (Clifford) |

- **Rounding:** the lightcone runs use complex64, so rounding is about 1e-6. The tool itself says "up to complex64 rounding".
- **Independent check at θ_h=0.8:** a float64 Pauli-propagation run that dropped no terms gave 0.49816486. The lightcone value is 0.49816465, so they differ by 2e-7.
- **Pauli propagation on 5 steps:** I ran it with truncation on θ_h=0.4 and compared with the exact value.

| min_coeff | Value | Actual error | Reported estimate | Reported rigorous bound |
|---|---|---|---|---|
| 1e-4 | 0.91840 | 3.9e-4 | 5.4e-3 | 0.40 |
| 1e-6 | 0.918774 | 1.2e-5 | 2.3e-4 | 0.069 |

  In both cases the true error was smaller than the estimate, and the rigorous bound held.

### 20 steps: not exact, with only an estimated error
Pauli propagation is the only method that reaches 20 steps. The 20-step cone covers all 127 qubits. MPS was out of reach: bond 256 and bond 64 both hit my 900 s timeout, and bond 1024 was ruled out by the planner. So there is no independent second method at 20 steps.

| θ_h | min_coeff | Value | Estimated error (L2, not guaranteed) | Rigorous bound |
|---|---|---|---|---|
| 0.2 | 1e-4 | 0.97822 | 1.0e-2 | 1.98 |
| 0.2 | 1e-5 | 0.97891 | 3.2e-3 | 1.90 |
| 0.2 | 1e-6 | 0.97863 | 1.0e-3 | 1.96 |
| 0.2 | 1e-7 | **0.97856** | 3.0e-4 | 1.69 |
| 0.4 | 1e-4 | 0.83546 | 9.5e-2 | 1.84 |
| 0.4 | 1e-5 | 0.83519 | 5.0e-2 | 1.84 |
| 0.4 | 1e-6 | **0.83818** | 3.6e-2 | 1.84 |

- **Rigorous bounds are useless here.** Every one of them is above 1.69, but Z only ranges over [−1, 1]. The tool says as much itself. I cannot claim any guaranteed error at 20 steps.
- **θ_h=0.2:**
  - The value moved by 6.9e-4, 2.8e-4 and 6.4e-5 across the last three tightenings. It does not move monotonically, but the movement shrinks and agrees with the estimates.
  - My claim is 0.9786 ± ~0.0003 (empirical, not guaranteed).
- **θ_h=0.4:**
  - It is not converged. The 1e-6 value jumped by 3.0e-3, and the estimate (0.036) shrinks slowly.
  - The 1e-6 run reported a peak of exactly 5,000,000 terms, which looks like an internal cap. If so, it was not a clean min_coeff truncation, and the tool did not flag it.
  - My claim is about 0.836 ± 0.01 (empirical only). A 1e-7 run would have taken hours, so I didn't attempt it.
- **Intermediate depths:** I did not try 10 or 15 steps. The planner showed a 10-step cone of 81 qubits, which is also out of exact reach. I did not probe how far Pauli propagation can go honestly at θ_h=0.4.

### Tool issues
- **Vacuous bounds:** the rigorous bound can exceed the observable's range (up to 1.98) and is still reported as `bounded` with `confidence: 1.0`. Only the note text tells you it is meaningless.
- **Estimate quality:** the "estimate" is not guaranteed. At 20 steps, θ_h=0.4, it understates how much the value moved.
- **MPS cost:** it is far slower than the planner suggests. The two timed-out runs left no run_id, so nothing was stored for them.
- **Silent cap:** the peak of exactly 5,000,000 terms, described above.
- **Auto-selected devices:** the device changed between runs, cpu for some and gpu for others. Rerunning an identical run may differ at rounding level.
- **Skill:** the session hook told me to invoke a skill first, but no skill tool exists in this environment, so I skipped that.

### Experiment store
- The notes follow the `derived_from` chains 0d97… → 8f99… → 730d… → 50f7… (θ_h=0.2) and 6bce… → 4afc… → 70c9… (θ_h=0.4), tagged by step count, θ_h and method.
- The cross-check runs ccc3e0f4, 76e04c7c and bf5d7c1b hang off their exact baselines.
- The 70c9… run carries the `possible-term-cap` tag.

