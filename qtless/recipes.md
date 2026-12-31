# Circuit recipes

A recipe describes a family of circuits over a graph: given a graph and a number of layers
`p`, it builds one circuit. Recipes are JSON (language version 1); the schema is
`qtless/schemas/recipe-1.json` and the checks are in `qtless/recipe.py`.

## Shape

| Field | Meaning |
|---|---|
| `recipe` | language version, `1` |
| `name` | a label; not part of the recipe's identity |
| `init` | steps run once, first (optional) |
| `layer` | steps run `p` times, layers numbered 1..p (at least one step) |
| `final` | steps run once, last (optional) |

A step is `{"gate": name, "on": "nodes" | "edges", "angle": expression}`. A one-qubit gate runs
on every node in index order; a two-qubit gate on every edge `(a, b)` as the graph lists it.
Gates: every qtless gate with one or two qubits and at most one angle (`h`, `x`, `rx`, `rzz`,
`cx`, `cp`, ...). `angle` is required for rotation gates and refused for the others.

A graph is `{"n": nodes, "edges": [[a, b], ...], "weights": [w, ...]}`; weights are optional
and default to 1. `p` runs from 1 to 100.
Through the MCP tools a circuit can be `{"recipe": {...}, "graph": {...}, "p": k}`, and the graph
can also be `{"suite": name, "instance": k}`, an instance of a frozen suite (`qtless/suites.py`).

## Angles

An angle is linear in at most one parameter: `c * param + d`.

| In an angle | Meaning |
|---|---|
| numbers, `pi` | constants: `pi/2`, `0.25`, `1e-3` |
| `w` | the current edge's weight (edge steps only; 1 for unweighted graphs) |
| a name | a parameter, optimised or swept later |
| `{l}` in a name | the layer number: `gamma{l}` is `gamma1` .. `gammap` (layer steps only) |
| `{e}` in a name | the edge index: one parameter per edge (edge steps only) |
| `{v}` in a name | the node index: one parameter per node (node steps only) |

`+ - * /` and parentheses work as usual; a parameter cannot multiply another parameter or
divide anything, and you can divide only by numbers and `pi`.
Numbers must be finite, `pi` and `w` are lower case (`Pi` would be a parameter, so it is
refused), and a placeholder may not touch a digit or another placeholder (`g{l}{e}` could give
two places the same name; write `g{l}_{e}`).

## Identity

Two recipes that build the same circuits have the same id when they differ only in `name`,
key order, omitted empty sections, gate-name case or angle spelling (`2*w*gamma{l}` and
`w*gamma{l}*2`). The id is the SHA-256 of the canonical JSON; numbers are compared after
floating-point arithmetic, so `0.3` and `0.1+0.2` are different recipes.

## Errors

Every mistake names its place and the fix, e.g.

```
[recipe_invalid] layer[1].angle: not linear: a parameter times a parameter
Next: an angle is c*param + d with numbers, pi and w (edge steps), e.g. '2*w*gamma{l}' or 'pi/2'
```

## Examples

QAOA for MaxCut (builds the same circuits as the `qaoa_maxcut` family):

```json
{"recipe": 1, "name": "qaoa",
 "init":  [{"gate": "h",   "on": "nodes"}],
 "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"},
           {"gate": "rx",  "on": "nodes", "angle": "2*beta{l}"}]}
```

Multi-angle QAOA: one cost angle per edge and one mixer angle per node, in every layer:

```json
{"recipe": 1, "name": "ma-qaoa",
 "init":  [{"gate": "h",   "on": "nodes"}],
 "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"},
           {"gate": "rx",  "on": "nodes", "angle": "2*beta{l}_{v}"}]}
```

An XY-style mixer on the edges in place of the X mixer:

```json
{"recipe": 1, "name": "qaoa-xy",
 "init":  [{"gate": "h",   "on": "nodes"}],
 "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"},
           {"gate": "rxx", "on": "edges", "angle": "beta{l}"},
           {"gate": "ryy", "on": "edges", "angle": "beta{l}"}]}
```

A final rotation layer after the QAOA layers, one angle shared by every node:

```json
{"recipe": 1, "name": "qaoa-final-ry",
 "init":  [{"gate": "h",   "on": "nodes"}],
 "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"},
           {"gate": "rx",  "on": "nodes", "angle": "2*beta{l}"}],
 "final": [{"gate": "ry",  "on": "nodes", "angle": "theta"}]}
```

## Recipes that write the cut into their parameters

With one angle per node (`theta{v}`), that final `ry` turns each `|+>` into `|0>` or `|1>`. The
optimiser then sets the cost angles to 0 and stores the best cut in the `theta`s: the ratio is
1 on every instance, and it says nothing about the circuit. A recipe whose node steps alone can
put each qubit into `|0>` or `|1>` at the evaluated p is flagged: `recipe_validate` returns
`"encodes_assignment": true` with a warning, and `candidate_decide` suggests discard. An `rz` per
node followed by an `rx` per node does it from p = 2.
