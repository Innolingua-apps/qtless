# Scenario: algorithm_search

Model: sonnet. Status: finished. 16 tool calls, 2 errors, 924 s, 17 turns, cost $0.14.

## Brief

Algorithm-search task: find a MaxCut circuit recipe that beats standard QAOA at the same depth.

1. In a project called qaoa-variants, enter standard QAOA as the baseline candidate, then
   propose at least two variants of it (each with its parent and a rationale), checking each
   recipe before you enter it.
2. Evaluate every candidate on the built-in 3reg-small suite, dev split, at p = 1, and read the
   ranked table. Compare only like with like.
3. Confirm the most promising variant on the held_out split, then record a keep or discard
   decision for every variant, citing the evaluations it rests on.
Report the ranked table, your decisions with their evidence, how sure you are, and anything
about the tools that slowed you down.

## Transcript

**→ project_create** `{"name": "qaoa-variants", "goal": "Find a MaxCut recipe beating standard QAOA at p=1 on 3reg-small"}`

**→ recipe_validate** `{"recipe": {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}], "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"}, {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}}`

← `{
  "name": "qaoa-variants",
  "goal": "Find a MaxCut recipe beating standard QAOA at p=1 on 3reg-small"
}`

← `{
  "id": "1fb4667bc65a4b8ea2f5876668e9bd9eb6c9283297f2ce5ccfbf3e10661c3517",
  "canonical": {
    "recipe": 1,
    "init": [
      {
        "gate": "h",
        "on": "nodes"
      }
    ],
    "layer": [
      {
        "gate": "rzz",
        "on": "edges",
        "angle": "2*w*gamma{l}"
      }... (594 chars)`

**→ recipe_validate** `{"recipe": {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}], "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"}, {"gate": "rz", "on": "nodes", "angle": "2*alpha{l}"}, {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}}`

← `{
  "id": "c0bb8e7acb3751303f2e8a95210385e7e8e9543cab737f9719d893142b51eedd",
  "canonical": {
    "recipe": 1,
    "init": [
      {
        "gate": "h",
        "on": "nodes"
      }
    ],
    "layer": [
      {
        "gate": "rzz",
        "on": "edges",
        "angle": "2*w*gamma{l}"
      }... (700 chars)`

**→ recipe_validate** `{"recipe": {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}], "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"}, {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}, {"gate": "ry", "on": "nodes", "angle": "2*delta{l}"}]}}`

← `{
  "id": "cae78bb7b306c7013a6e8a97c4ac0e93b5a22213a4d3f0f2a9eb680d3add0cd1",
  "canonical": {
    "recipe": 1,
    "init": [
      {
        "gate": "h",
        "on": "nodes"
      }
    ],
    "layer": [
      {
        "gate": "rzz",
        "on": "edges",
        "angle": "2*w*gamma{l}"
      }... (700 chars)`

**→ candidate_add** `{"project": "qaoa-variants", "name": "standard-qaoa", "recipe": {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}], "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"}, {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}, "rationale": "Baseline: H init, ZZ cost layer, RX mixer."}`

← `{
  "name": "standard-qaoa",
  "recipe": "1fb4667bc65a4b8ea2f5876668e9bd9eb6c9283297f2ce5ccfbf3e10661c3517",
  "canonical": {
    "final": [],
    "init": [
      {
        "gate": "h",
        "on": "nodes"
      }
    ],
    "layer": [
      {
        "angle": "2*w*gamma{l}",
        "gate": "rzz"... (659 chars)`

**→ candidate_add** `{"project": "qaoa-variants", "name": "rz-field", "parent": "standard-qaoa", "recipe": {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}], "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"}, {"gate": "rz", "on": "nodes", "angle": "2*alpha{l}"}, {"gate": "rx", "on": "nodes", "angle": ... (454 chars)`

← `{
  "name": "rz-field",
  "recipe": "c0bb8e7acb3751303f2e8a95210385e7e8e9543cab737f9719d893142b51eedd",
  "canonical": {
    "final": [],
    "init": [
      {
        "gate": "h",
        "on": "nodes"
      }
    ],
    "layer": [
      {
        "angle": "2*w*gamma{l}",
        "gate": "rzz",
   ... (896 chars)`

**→ candidate_add** `{"project": "qaoa-variants", "name": "rx-ry-mixer", "parent": "standard-qaoa", "recipe": {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}], "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"}, {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}, {"gate": "ry", "on": "nodes", "angle"... (467 chars)`

← `{
  "name": "rx-ry-mixer",
  "recipe": "cae78bb7b306c7013a6e8a97c4ac0e93b5a22213a4d3f0f2a9eb680d3add0cd1",
  "canonical": {
    "final": [],
    "init": [
      {
        "gate": "h",
        "on": "nodes"
      }
    ],
    "layer": [
      {
        "angle": "2*w*gamma{l}",
        "gate": "rzz",
... (866 chars)`

**→ evaluate** `{"project": "qaoa-variants", "candidate": "standard-qaoa", "suite": "3reg-small", "p": 1}`

**→ evaluate** `{"project": "qaoa-variants", "candidate": "rz-field", "suite": "3reg-small", "p": 1}`

**→ evaluate** `{"project": "qaoa-variants", "candidate": "rx-ry-mixer", "suite": "3reg-small", "p": 1}`

← `{
  "candidate": "standard-qaoa",
  "evaluation": {
    "id": "c4c58b3ba53844cabbcfcec54b3db6e3",
    "status": "complete",
    "cached": false,
    "split": "dev",
    "p": 1,
    "summary": {
      "instances": 12,
      "mean_ratio": 0.7765659103516945,
      "worst_ratio": 0.7409646875010867,
  ... (1801 chars)`

← `{
  "candidate": "rz-field",
  "evaluation": {
    "id": "2da3c351d5e340d5ae48a5eab28eb146",
    "status": "complete",
    "cached": false,
    "split": "dev",
    "p": 1,
    "summary": {
      "instances": 12,
      "mean_ratio": 0.7765659103516943,
      "worst_ratio": 0.7409646875010861,
      "... (1834 chars)`

← `{
  "candidate": "rx-ry-mixer",
  "evaluation": {
    "id": "0c1522a54595498b9b18ff1639a30138",
    "status": "complete",
    "cached": false,
    "split": "dev",
    "p": 1,
    "summary": {
      "instances": 12,
      "mean_ratio": 0.7765659103516943,
      "worst_ratio": 0.7409646875010865,
    ... (1837 chars)`

**→ evaluate** `{"project": "qaoa-variants", "candidate": "rx-ry-mixer", "suite": "3reg-small", "p": 1, "split": "held_out"}`

**→ leaderboard** `{"project": "qaoa-variants", "suite": "3reg-small", "p": 1}`

← `{
  "candidate": "rx-ry-mixer",
  "evaluation": {
    "id": "99e4b8ed86c044aa97ae3c96cddaef08",
    "status": "complete",
    "cached": false,
    "split": "held_out",
    "p": 1,
    "summary": {
      "instances": 4,
      "mean_ratio": 0.7666170319936796,
      "worst_ratio": 0.7554000978871361,
... (1819 chars)`

← `{
  "setting": {
    "suite": "3reg-small",
    "split": "dev",
    "p": 1,
    "protocol_id": "1f953c35c2a6f86294d5d889e7d2721d23836f4214951ec6b157cfd9e12bdd85"
  },
  "reference": "standard-qaoa",
  "rows": [
    {
      "name": "standard-qaoa",
      "evaluation": "c4c58b3ba53844cabbcfcec54b3db6e... (1648 chars)`

Both variants tied the baseline, so I'm recording discard decisions for them now.

**→ candidate_decide** `{"project": "qaoa-variants", "candidate": "rx-ry-mixer", "verdict": "discard", "reason": "Ties the baseline on all 12 dev and all 4 held_out instances (differences ~1e-16, float noise). It costs one extra parameter and one extra gate layer for no gain.", "evidence": ["0c1522a54595498b9b18ff1639a3013... (376 chars)`

**error** ← `Error executing tool candidate_decide: [search_invalid] evidence: evaluation c4c58b3ba53844cabbcfcec54b3db6e3 is not of candidate 'rx-ry-mixer''s recipe
Next: a candidate is {name, recipe, parent (optional candidate name), rationale, author: ai | human}; decide with verdict keep | discard, a reason ... (334 chars)`

**→ candidate_decide** `{"project": "qaoa-variants", "candidate": "rz-field", "verdict": "discard", "reason": "Ties the baseline on all 12 dev instances (differences ~1e-16). It costs one extra parameter and about 40% more optimiser calls. I did not run it on held_out, since dev showed no gain.", "evidence": ["2da3c351d5e3... (359 chars)`

**error** ← `Error executing tool candidate_decide: [search_invalid] evidence: evaluation c4c58b3ba53844cabbcfcec54b3db6e3 is not of candidate 'rz-field''s recipe
Next: a candidate is {name, recipe, parent (optional candidate name), rationale, author: ai | human}; decide with verdict keep | discard, a reason and... (331 chars)`

**→ candidate_decide** `{"project": "qaoa-variants", "candidate": "rx-ry-mixer", "verdict": "discard", "reason": "Ties the baseline on all 12 dev and all 4 held_out instances (paired differences ~1e-16, float noise). It costs one extra parameter and one extra gate layer for no gain.", "evidence": ["0c1522a54595498b9b18ff16... (347 chars)`

← `{
  "decision": {
    "verdict": "discard",
    "reason": "Ties the baseline on all 12 dev and all 4 held_out instances (paired differences ~1e-16, float noise). It costs one extra parameter and one extra gate layer for no gain.",
    "evidence": [
      "0c1522a54595498b9b18ff1639a30138",
      "99... (1079 chars)`

**→ candidate_decide** `{"project": "qaoa-variants", "candidate": "rz-field", "verdict": "discard", "reason": "Ties the baseline on all 12 dev instances (differences ~1e-16). It costs one extra parameter and about 36% more optimiser calls. I did not run it on held_out, since dev showed no gain.", "evidence": ["2da3c351d5e3... (323 chars)`

← `{
  "decision": {
    "verdict": "discard",
    "reason": "Ties the baseline on all 12 dev instances (differences ~1e-16). It costs one extra parameter and about 36% more optimiser calls. I did not run it on held_out, since dev showed no gain.",
    "evidence": [
      "2da3c351d5e340d5ae48a5eab28eb... (1050 chars)`

I didn't find a recipe that beats standard QAOA at p = 1. Both variants matched it exactly, so I discarded both.

## Ranked table (3reg-small, dev, p = 1, default protocol)

| Rank | Candidate | Mean ratio | Worst ratio | Params | 2-qubit gates | Paired difference vs baseline (SE) | W/T/L |
|---|---|---|---|---|---|---|---|
| 1 | standard-qaoa (baseline) | 0.77657 | 0.74096 | 2 | 19.5 | n/a | n/a |
| 2 | rz-field (parent: standard-qaoa) | 0.77657 | 0.74096 | 3 | 19.5 | −1.6e-16 (1.3e-16) | 0/12/0 |
| 3 | rx-ry-mixer (parent: standard-qaoa) | 0.77657 | 0.74096 | 3 | 19.5 | −2.1e-16 (4.2e-17) | 0/12/0 |

- **standard-qaoa:** Hadamard on every qubit, then an RZZ cost layer with angle `2*w*gamma`, then an RX mixer with angle `2*beta`.
- **rz-field:** adds an RZ rotation with its own angle `alpha` before the RX mixer.
- **rx-ry-mixer:** adds an RY rotation with its own angle `delta` after the RX mixer.

I ran `recipe_validate` on all three before entering them. Every ratio is a lower bound, because the optimiser may miss the best parameters.

## Decisions and evidence

- **rx-ry-mixer: discard.** It tied the baseline on all 12 dev instances (evaluation `0c1522a5…`) and all 4 held_out instances (`99e4b8ed…`). The differences are about 1e-16, which is float noise. It costs one extra parameter and one extra gate layer for no gain.
- **rz-field: discard.** It tied the baseline on all 12 dev instances (`2da3c351…`). It has one more parameter and used about 36% more optimiser calls. I did not run it on held_out, since dev showed nothing to confirm.
- I picked rx-ry-mixer for the held_out check arbitrarily, because the two variants were indistinguishable on dev.

## How sure I am

I'm confident neither variant helps. The result is not a lucky or unlucky optimiser run, because the variants reproduce the baseline's value to about 1e-16 on every instance.

This was predictable. At p = 1 the state starts from the all-plus state, and the extra single-qubit rotations don't add any expressive power on top of the best (gamma, beta) point. A real improvement would need something structurally different. Candidates I haven't tried are a different initial state, weighted or per-edge angles, or an entangling mixer, such as one built from RZZ/RXX gates.

## What slowed me down

- **Evidence rules:** `candidate_decide` only accepts evaluations of the candidate's own recipe. My first attempt cited the baseline's evaluation and was rejected. The paired comparison with the baseline is stored inside each candidate's own evaluation, so this didn't lose any information.
- **Run time:** Each dev evaluation took 3–5 minutes (198 s for the baseline, 276–309 s for the variants). The baseline is re-run, or fetched from cache, inside every evaluation.
- **No direct hold-out for the baseline:** The held_out reference was computed separately (`44fb14f2…`) and can't be cited as evidence for a variant.
- **Decision hint:** The suggested verdict for rx-ry-mixer read "worse than the reference". That's just a −2e-16 difference being treated as significant at SE 4e-17, so it's a rounding artifact, not a real loss.
- **Recipe format:** I had to infer the recipe format from `recipe_validate` output. The docs file wasn't reachable from my tools.


## Friction log (2026-10-11)

Run: sonnet, 16 tool calls, 2 errors, 924 s, $0.14. Claude proposed two variants (an `rz` field
before the mixer, an extra `ry` mixer), evaluated all three on `3reg-small` dev at p = 1,
confirmed one on held-out, and discarded both with evidence. Both variants equal QAOA to 1e-16 on
every instance (at p = 1 they add nothing at the optimum), which Claude worked out itself.

| # | Friction | Effect | Where it goes |
|---|---|---|---|
| 1 | `candidate_decide` refused the reference's evaluation as evidence | 2 errors, 2 retries | planned: accept the reference's evaluations in the same setting; say so in the hint |
| 2 | The evidence error repeated the generic candidate hint | the retry was a guess | same issue |
| 3 | The suggested verdict called a -2e-16 difference "worse" (SE 4e-17) | wrong advice | fixed here: differences below the tie threshold (1e-6) are level, in the verdict and the ranked table |
| 4 | The recipe format had to be inferred from `recipe_validate` output | slower start | planned: the recipe grammar reachable from the tools |
| 5 | Each evaluation took 3 to 5 minutes; the reference is evaluated inside the first call | most of the 924 s | QAOA cost layers as one diagonal pass (4.2x per gradient), and later work for the rest |
| 6 | Nothing says a variant is equivalent to the reference | Claude had to reason it out | planned: flag a variant that ties the reference on every instance |
