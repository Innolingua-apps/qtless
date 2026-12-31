"""Circuit_validate, circuit_describe, plan and run over MCP, called in process."""
import json

import anyio
import numpy as np
import pytest

pytest.importorskip("mcp")

import qtless as ql  # noqa: E402
from qtless import qasm  # noqa: E402

BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'


def call(name, **args):
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless.mcp_server import server

    try:
        out = anyio.run(server.call_tool, name, args)
    except ToolError as e:  # in process, a tool's error is raised rather than returned
        raise RuntimeError(str(e)) from e
    text = out.content[0].text if out.content else ""
    if out.is_error:
        raise RuntimeError(text)
    return out.structured_content if out.structured_content is not None else json.loads(text)


# -- validate and describe----------------------------------------------------------------
def test_validate_accepts_qasm_and_json():
    assert call("circuit_validate", circuit=BELL) == {"valid": True, "errors": [], "num_qubits": 2, "num_ops": 2}
    js = {"num_qubits": 2, "ops": [{"gate": "h", "qubits": [0]}, {"gate": "rzz", "qubits": [0, 1], "params": ["2*g"]}]}
    out = call("circuit_validate", circuit=js)
    assert out["valid"] and out["num_ops"] == 2


def test_validate_reports_a_syntax_error_with_its_line():
    out = call("circuit_validate", circuit=BELL.replace("cx q[0],q[1];", "cx q[0],q[1]\nh q[0];;(;"))
    assert not out["valid"]
    assert out["errors"][0]["line"] >= 5 and out["errors"][0]["message"]


def test_validate_reports_an_unknown_gate_in_qasm_and_json():
    out = call("circuit_validate", circuit=BELL.replace("h q[0];", "foo q[0];"))
    assert not out["valid"] and out["errors"][0]["line"] == 4 and "foo" in out["errors"][0]["message"]
    out = call("circuit_validate", circuit={"num_qubits": 1, "ops": [{"gate": "h", "qubits": [0]},
                                                                    {"gate": "foo", "qubits": [0]}]})
    assert not out["valid"] and out["errors"][0]["op"] == 1 and "foo" in out["errors"][0]["message"]


def test_describe_summarises_and_draws_small_circuits():
    c = ql.Circuit(3)
    c.h(0); c.cx(0, 1); c.rz(ql.Param("t"), 2); c.cx(1, 2)
    d = call("circuit_describe", circuit=qasm.dumps(c))
    assert (d["num_qubits"], d["num_ops"], d["depth"]) == (3, 4, 3)
    assert d["gates"] == {"h": 1, "cx": 2, "rz": 1} and d["two_qubit_gates"] == 2
    assert d["parameters"] == ["t"] and d["clifford"] is False
    lines = d["diagram"].splitlines()
    assert len(lines) == 3 and lines[0].startswith("q0") and "H" in lines[0]
    big = call("circuit_describe", circuit=qasm.dumps(ql.random_circuit(40, 10, seed=1)))
    assert big["diagram"] is None and big["num_qubits"] == 40
    assert call("circuit_describe", circuit=BELL)["clifford"] is True


# -- plan and run ------------------------------------------------------------------------
def test_plan_returns_the_explanation_without_running():
    out = call("plan", circuit=qasm.dumps(ql.random_circuit(40, 6, seed=2)), observable="Z5")
    assert out["method"] in ("lightcone", "mps", "pauliprop", "tensornet")
    assert "method" in out["explanation"] and "why" in out["explanation"]


def test_run_matches_simulate():
    c = ql.random_circuit(6, 5, seed=3)
    out = call("run", circuit=qasm.dumps(c), observable="Z0 Z1 + 0.5 X2", device="cpu")
    r = ql.simulate(c, "Z0 Z1 + 0.5 X2", device="cpu")
    assert out["expectation"] == r.expectation
    assert out["method"] == r.plan.method and out["exactness"]["kind"] == r.exactness.kind
    assert out["seconds"] >= 0 and out["run_id"] is None


def test_run_with_params_shots_method_and_record(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    c = ql.Circuit(2)
    c.rx(ql.Param("a"), 0); c.cx(0, 1)
    src = qasm.dumps(c)
    out = call("run", circuit=src, observable="Z1", params={"a": 0.3}, shots=500, seed=7,
               method="statevector", device="cpu", record=True)
    r = ql.simulate(c, "Z1", shots=500, params={"a": 0.3}, seed=7, method="statevector", device="cpu")
    assert out["expectation"] == pytest.approx(np.cos(0.3)) and out["expectation"] == r.expectation
    assert dict(out["counts"]) == r.counts and out["shots"] == 500
    from qtless.store import Store
    assert out["run_id"] and Store(tmp_path).get_run(out["run_id"])


def test_run_refuses_missing_parameter_values():
    c = ql.Circuit(1)
    c.rx(ql.Param("a"), 0)
    with pytest.raises(Exception, match="a"):
        call("run", circuit=qasm.dumps(c), observable="Z0")
