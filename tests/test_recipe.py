"""The recipe language, v1."""
import math
import re

import pytest

from qtless.circuit import Param
from qtless.recipe import (
    QAOA,
    RecipeError,
    angle_text,
    angle_value,
    encodes_assignment,
    parse_angle,
)


@pytest.mark.parametrize("text, canon", [
    ("2*w*gamma{l}", "2*w*gamma{l}"),
    ("w*gamma{l}*2", "2*w*gamma{l}"),
    ("  2 * beta{l} ", "2*beta{l}"),
    ("-theta", "-theta"),
    ("pi/2", "0.5*pi"),
    ("1e-3", "0.001"),
    ("-(gamma{l} - pi)", "-gamma{l} + pi"),
    ("gamma + w*gamma", "gamma + w*gamma"),
    ("3", "3"),
    ("gamma{l}_{e}/pi", "gamma{l}_{e}/pi"),
    ("0*gamma", "0"),
])
def test_parse_forms(text, canon):
    assert angle_text(parse_angle(text)) == canon


@pytest.mark.parametrize("text, why", [
    ("", "empty"),
    ("gamma*beta", "not linear"),
    ("gamma + beta", "one parameter"),
    ("gamma*gamma", "not linear"),
    ("1/0", "division by zero"),
    ("1/gamma", "divide by"),
    ("1/w", "divide by"),
    ("2*(gamma", "expected ')'"),
    ("2 gamma", "unexpected 'gamma'"),
    ("gamma{x}", "unexpected"),
    ("sin(gamma)", "unexpected '('"),
])
def test_parse_errors(text, why):
    with pytest.raises(RecipeError, match=re.escape(why)):
        parse_angle(text)


def test_angle_values():
    assert angle_value(parse_angle("2*w*gamma{l}"), 0.5, 3, 7, None) == Param("gamma3", 1.0, 0.0)
    assert angle_value(parse_angle("gamma{l}_{e} + pi"), 1.0, 2, 4, None) == Param("gamma2_4", 1.0, math.pi)
    assert angle_value(parse_angle("theta{v}"), 1.0, None, None, 5) == Param("theta5", 1.0, 0.0)
    assert angle_value(parse_angle("pi/4"), 1.0, None, None, 0) == pytest.approx(math.pi / 4)


from qtless.recipe import GATE_NAMES, canonical_json, recipe_id, validate  # noqa: E402


def _with(**changes):
    r = {"recipe": 1, "layer": [{"gate": "rx", "on": "nodes", "angle": "beta{l}"}]}
    r.update(changes)
    return r


def test_validate_fills_defaults_and_drops_the_name():
    out = validate(dict(QAOA))
    assert out == {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
                   "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"},
                             {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}],
                   "final": []}


def test_gate_names_are_the_one_and_two_qubit_gates_with_at_most_one_angle():
    assert "rzz" in GATE_NAMES and "h" in GATE_NAMES and "cx" in GATE_NAMES
    assert "ccx" not in GATE_NAMES and "u3" not in GATE_NAMES


@pytest.mark.parametrize("recipe, path, why", [
    ([], "", "JSON object"),
    (_with(recipe=2), "recipe", "version"),
    ({"layer": [{"gate": "h", "on": "nodes"}]}, "recipe", "version"),
    (_with(layers=3), "layers", "unknown field"),
    (_with(layer=[]), "layer", "at least one step"),
    (_with(init="h"), "init", "list of steps"),
    (_with(layer=[{"gate": "rxx", "on": "nodes", "angle": "a"}]), "layer[0].on", "two-qubit gate"),
    (_with(layer=[{"gate": "h", "on": "edges"}]), "layer[0].on", "one-qubit gate"),
    (_with(layer=[{"gate": "h", "on": "qubits"}]), "layer[0].on", "'nodes' or 'edges'"),
    (_with(layer=[{"gate": "u3", "on": "nodes", "angle": "a"}]), "layer[0].gate", "not a recipe gate"),
    (_with(layer=[{"gate": "ccx", "on": "nodes"}]), "layer[0].gate", "not a recipe gate"),
    (_with(layer=[{"gate": "rx", "on": "nodes"}]), "layer[0].angle", "needs an angle"),
    (_with(layer=[{"gate": "h", "on": "nodes", "angle": "a"}]), "layer[0].angle", "takes no angle"),
    (_with(layer=[{"gate": "rx", "on": "nodes", "angle": "a*b"}]), "layer[0].angle", "not linear"),
    (_with(layer=[{"gate": "rx", "on": "nodes", "angle": "a", "qubit": 0}]), "layer[0].qubit", "unknown field"),
    (_with(final=[{"gate": "rx", "on": "nodes", "angle": ["a"]}]), "final[0].angle", "text or a number"),
])
def test_validate_errors_name_the_path(recipe, path, why):
    with pytest.raises(RecipeError, match=why) as ei:
        validate(recipe)
    assert ei.value.path == path and ei.value.hint


@pytest.mark.parametrize("step, section, why", [
    ({"gate": "rx", "on": "nodes", "angle": "beta{l}"}, "init", "{l}"),
    ({"gate": "rx", "on": "nodes", "angle": "beta{l}"}, "final", "{l}"),
    ({"gate": "rx", "on": "nodes", "angle": "beta{e}"}, "layer", "{e}"),
    ({"gate": "rzz", "on": "edges", "angle": "g{v}"}, "layer", "{v}"),
    ({"gate": "rx", "on": "nodes", "angle": "w*beta"}, "layer", "w is the edge weight"),
    ({"gate": "rx", "on": "nodes", "angle": "beta + pi*w"}, "layer", "w is the edge weight"),
])
def test_step_placeholder_rules(step, section, why):
    with pytest.raises(RecipeError, match=re.escape(why)) as ei:
        validate(_with(**{section: [step]}))
    assert ei.value.path == f"{section}[0].angle"


def test_numbers_are_angles_too():
    assert validate(_with(layer=[{"gate": "rx", "on": "nodes", "angle": 0.5}]))["layer"][0]["angle"] == "0.5"


def test_canonical_id_ignores_spelling():
    a = {"recipe": 1, "name": "one", "layer": [{"gate": "RZZ", "on": "edges", "angle": "2*w*gamma{l}"}]}
    b = {"layer": [{"angle": "w * gamma{l} * 2", "on": "edges", "gate": "rzz"}], "final": [], "recipe": 1,
         "name": "two", "init": []}
    assert canonical_json(a) == canonical_json(b) and recipe_id(a) == recipe_id(b)
    assert len(recipe_id(a)) == 64
    c = {"recipe": 1, "layer": [{"gate": "rzz", "on": "edges", "angle": "2*gamma{l}"}]}
    assert recipe_id(c) != recipe_id(a)


from qtless import families, qasm  # noqa: E402
from qtless.recipe import build  # noqa: E402

RING6 = {"n": 6, "edges": [[k, (k + 1) % 6] for k in range(6)]}


def test_build_runs_init_layers_and_final_in_order():
    r = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
         "layer": [{"gate": "rzz", "on": "edges", "angle": "gamma{l}_{e}"}],
         "final": [{"gate": "rx", "on": "nodes", "angle": "theta{v}"}]}
    c = build(r, {"n": 3, "edges": [[0, 1], [1, 2]]}, 2)
    assert [op.name for op in c.ops] == ["h"] * 3 + ["rzz"] * 4 + ["rx"] * 3
    assert c.parameters == ["gamma1_0", "gamma1_1", "gamma2_0", "gamma2_1", "theta0", "theta1", "theta2"]


def test_weights_scale_edge_angles():
    c = build(QAOA, {"n": 2, "edges": [[0, 1]], "weights": [0.25]}, 1)
    assert c.ops[2].params[0] == Param("gamma1", 0.5, 0.0)


@pytest.mark.parametrize("p", [2, 3, 5])
def test_qaoa_recipe_matches_the_family(p):
    fam = families.qaoa_maxcut({"edges": RING6["edges"], "layers": p})
    assert qasm.circuit_hash(build(QAOA, RING6, p)) == qasm.circuit_hash(fam)


def test_qaoa_recipe_matches_the_family_at_p1_after_renaming():
    fam = families.qaoa_maxcut({"edges": RING6["edges"], "layers": 1})
    ours = qasm.canonical(build(QAOA, RING6, 1)).replace("gamma1", "gamma").replace("beta1", "beta")
    assert ours == qasm.canonical(fam)


@pytest.mark.parametrize("p", [0, -1, 2.0, True, 101, "2"])
def test_build_rejects_bad_p(p):
    with pytest.raises(RecipeError, match="p ") as ei:
        build(QAOA, RING6, p)
    assert ei.value.path == "p"


@pytest.mark.parametrize("graph, path", [
    ({"n": 3, "edges": [[0, 3]]}, "graph.edges[0]"),
    ({"n": 3, "edges": [[1, 1]]}, "graph.edges[0]"),
    ({"n": 3, "edges": [[0, 1, 2]]}, "graph.edges[0]"),
    ({"n": 3, "edges": [[0, 1]], "weights": [1, 2]}, "graph.weights"),
    ({"n": 3, "edges": [[0, 1]], "weights": [float("nan")]}, "graph.weights"),
    ({"n": 0, "edges": []}, "graph.n"),
    ({"edges": [[0, 1]]}, "graph.n"),
    ([[0, 1]], "graph"),
])
def test_build_rejects_bad_graphs(graph, path):
    with pytest.raises(RecipeError) as ei:
        build(QAOA, graph, 1)
    assert ei.value.path == path


def test_mcp_reports_recipe_errors_with_their_code():
    pytest.importorskip("mcp")
    from qtless.tools.core import _tool_error

    e = RecipeError("layer[1].angle", "'a*b' is not linear", "an angle is c*param + d")
    assert str(_tool_error(e)) == "[recipe_invalid] layer[1].angle: 'a*b' is not linear\nNext: an angle is c*param + d"


import json  # noqa: E402
from pathlib import Path  # noqa: E402

import qtless  # noqa: E402
from qtless.recipe import FIELDS, SELECTORS, STEP_FIELDS  # noqa: E402

SCHEMA = Path(qtless.__file__).parent / "schemas" / "recipe-1.json"


def test_schema_matches_the_code():
    s = json.loads(SCHEMA.read_text())
    step = s["$defs"]["step"]
    assert set(s["properties"]) == FIELDS and s["required"] == ["recipe", "layer"]
    assert s["properties"]["recipe"]["const"] == 1 and s["additionalProperties"] is False
    assert set(step["properties"]) == STEP_FIELDS and step["additionalProperties"] is False
    assert step["properties"]["gate"]["enum"] == GATE_NAMES
    assert step["properties"]["on"]["enum"] == list(SELECTORS)


def test_schema_accepts_what_the_code_accepts():
    jsonschema = pytest.importorskip("jsonschema")
    s = json.loads(SCHEMA.read_text())
    jsonschema.validate(QAOA, s)
    jsonschema.validate(validate(QAOA), s)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**QAOA, "layers": 2}, s)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**QAOA, "layer": []}, s)


DOC = Path(qtless.__file__).parent / "recipes.md"


def test_every_recipe_in_the_reference_validates_and_builds():
    blocks = re.findall(r"```json\n(.*?)```", DOC.read_text(), re.S)
    recipes = [json.loads(b) for b in blocks if '"recipe"' in b]
    assert len(recipes) >= 4
    for r in recipes:
        assert build(r, RING6, 2).ops


# final review fixes


@pytest.mark.parametrize("angle", ["1e999", "1e999-1e999", "0*1e999", "1e999*beta", float("inf"), float("nan")])
def test_non_finite_angles_are_refused(angle):
    with pytest.raises(RecipeError, match="finite") as ei:
        validate(_with(layer=[{"gate": "rx", "on": "nodes", "angle": angle}]))
    assert ei.value.path == "layer[0].angle"


@pytest.mark.parametrize("angle", ["g{l}{e}", "g1{e}", "g{e}1", "g{l}_1{e}"])
def test_placeholders_next_to_digits_or_each_other_are_refused(angle):
    with pytest.raises(RecipeError, match="separate") as ei:
        validate(_with(layer=[{"gate": "rzz", "on": "edges", "angle": angle}]))
    assert ei.value.path == "layer[0].angle"


@pytest.mark.parametrize("angle", ["Pi/2", "PI", "W", "1 - Pi"])
def test_constants_in_the_wrong_case_are_refused(angle):
    with pytest.raises(RecipeError, match="lower case"):
        validate(_with(layer=[{"gate": "rzz", "on": "edges", "angle": angle}]))


@pytest.mark.parametrize("graph, path", [
    ({"n": 3, "Edges": [[0, 1]]}, "graph.Edges"),
    ({"n": 3, "edges": None}, "graph.edges"),
    ({"n": 3, "edges": 5}, "graph.edges"),
    ({"n": 3, "edges": ""}, "graph.edges"),
    ({"n": 3, "edges": {"0": [0, 1]}}, "graph.edges"),
])
def test_graph_shape_mistakes_are_refused(graph, path):
    with pytest.raises(RecipeError) as ei:
        build(QAOA, graph, 1)
    assert ei.value.path == path


def test_a_null_angle_counts_as_no_angle():
    out = validate(_with(init=[{"gate": "h", "on": "nodes", "angle": None}]))
    assert out["init"] == [{"gate": "h", "on": "nodes"}]
    with pytest.raises(RecipeError, match="h takes no angle"):
        validate(_with(init=[{"gate": "h", "on": "nodes", "angle": 0.5}]))


H = [{"gate": "h", "on": "nodes"}]
COST_V = {"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"}
MA_V = {"recipe": 1, "init": H, "layer": [COST_V, {"gate": "rx", "on": "nodes", "angle": "2*beta{l}_{v}"}]}


@pytest.mark.parametrize("recipe, encodes", [
    # a per-node final ry turns each |+> into |0> or |1>: the optimiser writes the cut into theta
    ({**MA_V, "final": [{"gate": "ry", "on": "nodes", "angle": "theta{v}"}]}, True),
    ({"recipe": 1, "layer": [COST_V, {"gate": "rx", "on": "nodes", "angle": "beta{l}_{v}"}]}, True),  # from |0>
    (MA_V, False),  # |+> is an eigenstate of rx
    ({**MA_V, "layer": MA_V["layer"] + [{"gate": "rz", "on": "nodes", "angle": "phi{l}_{v}"}]}, False),
    ({**MA_V, "layer": [COST_V, {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}],
      "final": [{"gate": "ry", "on": "nodes", "angle": "theta"}]}, False),  # one shared angle: no assignment
    (QAOA, False),
])
def test_a_recipe_that_can_write_a_cut_into_its_parameters_is_flagged(recipe, encodes):
    assert encodes_assignment(recipe, 1) is encodes


def test_more_layers_can_write_a_cut_that_one_cannot():
    rz_mixer = {**MA_V, "layer": MA_V["layer"] + [{"gate": "rz", "on": "nodes", "angle": "phi{l}_{v}"}]}
    assert not encodes_assignment(rz_mixer, 1) and encodes_assignment(rz_mixer, 2)
