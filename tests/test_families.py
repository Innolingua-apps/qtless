"""Circuit families and circuits by file path in the MCP tools."""
import collections
import json
import math

import pytest

pytest.importorskip("mcp")

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from qtless import families, qasm  # noqa: E402
from qtless.mcp_server import server
from qtless.tools import load_circuit  # noqa: E402


def _ops(c):
    return [(o.name, tuple(o.qubits), tuple(round(float(p), 9) for p in o.params)) for o in c.ops]


def test_heavy_hex_is_ibm_eagle():
    edges = families.heavy_hex_127()
    degree = collections.Counter(q for e in edges for q in e)
    assert len(edges) == 144 and sorted(degree) == list(range(127))
    assert max(degree.values()) == 3
    assert {(0, 14), (14, 18), (20, 33), (33, 39), (96, 109), (109, 114), (112, 126)} <= set(edges)


def test_kicked_ising_line_matches_written_out_qasm():
    n, steps, theta = 20, 3, 0.6
    lines = ['OPENQASM 2.0;', 'include "qelib1.inc";', f'qreg q[{n}];']
    for _ in range(steps):
        lines += [f'rx({theta}) q[{i}];' for i in range(n)]
        lines += [f'rzz({-math.pi / 2}) q[{i}],q[{i + 1}];' for i in range(0, n - 1, 2)]
        lines += [f'rzz({-math.pi / 2}) q[{i}],q[{i + 1}];' for i in range(1, n - 1, 2)]
    built = families.build({"family": "kicked_ising", "n": n, "steps": steps, "theta_h": theta})
    assert _ops(built) == _ops(qasm.parse("\n".join(lines)))


def test_symbolic_angles_and_qaoa_parameters():
    c = families.build({"family": "kicked_ising", "lattice": "grid", "rows": 2, "cols": 3, "steps": 2,
                        "theta_h": "theta"})
    assert c.num_qubits == 6 and c.parameters == ["theta"]
    q = families.build({"family": "qaoa_maxcut", "edges": [[0, 1], [1, 2]], "layers": 2})
    assert q.num_qubits == 3 and sorted(q.parameters) == ["beta1", "beta2", "gamma1", "gamma2"]
    assert families.build({"family": "ghz", "n": 5}).counts() == {"h": 1, "cx": 4}


@pytest.mark.parametrize("spec, words", [
    ({"family": "nope"}, "unknown family"),
    ({"family": "ghz", "n": 1}, "n must be"),
    ({"family": "kicked_ising", "n": 4, "steps": 2}, "theta_h"),
    ({"family": "kicked_ising", "lattice": "torus", "steps": 1, "theta_h": 1}, "lattice"),
    ({"family": "qaoa_maxcut", "edges": [[0, 0]]}, "edges"),
])
def test_bad_family_arguments_are_named(spec, words):
    with pytest.raises(families.FamilyError, match=words):
        families.build(spec)


def _call(name, args):
    import anyio

    async def go():
        try:
            out = await server.call_tool(name, args)
        except ToolError as e:
            return {"error": str(e)}
        return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)

    return anyio.run(go)


def test_run_by_family_and_by_path(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_CIRCUIT_ROOT", str(tmp_path))
    spec = {"family": "kicked_ising", "n": 40, "steps": 4, "theta_h": 0.6}
    (tmp_path / "ki.qasm").write_text(qasm.dumps(families.build(spec)))
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "bell.json").write_text(json.dumps(
        {"num_qubits": 2, "ops": [{"gate": "h", "qubits": [0]}, {"gate": "cx", "qubits": [0, 1]}]}))
    by_family = _call("run", {"circuit": spec, "observable": "Z20"})
    by_path = _call("run", {"circuit": {"path": "ki.qasm"}, "observable": "Z20"})
    assert by_family["exactness"]["kind"] == "exact"
    assert by_path["expectation"] == pytest.approx(by_family["expectation"], abs=1e-6)
    assert _call("run", {"circuit": {"path": "sub/bell.json"}, "observable": "Z0 Z1"})["expectation"] == \
        pytest.approx(1.0)
    d = _call("circuit_describe", {"circuit": {"family": "qaoa_maxcut", "n": 4}})
    assert sorted(d["parameters"]) == ["beta", "gamma"]


def test_paths_outside_the_root_and_missing_files_are_refused(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    (tmp_path / "secret.qasm").write_text('OPENQASM 2.0; qreg q[1];')
    monkeypatch.setenv("QTLESS_CIRCUIT_ROOT", str(root))
    for path, words in [("../secret.qasm", "outside"), (str(tmp_path / "secret.qasm"), "outside"),
                        ("missing.qasm", "no file")]:
        out = _call("circuit_describe", {"circuit": {"path": path}})
        assert out["error"].count("[circuit_invalid]") == 1 and words in out["error"], out
    v = _call("circuit_validate", {"circuit": {"family": "ghz", "n": 0}})
    assert v["valid"] is False and "n must be" in v["errors"][0]["message"]


def test_load_circuit_family_inside_a_json_file(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_CIRCUIT_ROOT", str(tmp_path))
    (tmp_path / "f.json").write_text(json.dumps({"family": "ghz", "n": 3}))
    assert load_circuit({"path": "f.json"}).num_qubits == 3


def test_graph_given_as_an_object_says_where_edges_and_n_go():
    spec = {"family": "qaoa_maxcut", "graph": {"edges": [[0, 1], [1, 2]], "n": 6}, "p": 1}
    with pytest.raises(families.FamilyError, match=r"graph must be a name.*'edges', 'n'.*top level"):
        families.build(spec)
    assert families.build({"family": "qaoa_maxcut", "graph": "ring", "n": 6}).num_qubits == 6
