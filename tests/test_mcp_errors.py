"""Every tool error has a code, a plain message and a suggested next step."""
import re

import anyio
import pytest

pytest.importorskip("mcp")

import qtless as ql  # noqa: E402
from qtless import qasm  # noqa: E402

BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'


def _err(name, **args):
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless.mcp_server import server

    with pytest.raises(ToolError) as ei:
        anyio.run(server.call_tool, name, args)
    text = str(ei.value).removeprefix(f"Error executing tool {name}: ")
    m = re.fullmatch(r"\[(\w+)\] (.+)\nNext: (.+)", text, re.S)
    assert m, text
    return m.group(1), m.group(2), m.group(3)


def _param_circuit():
    c = ql.Circuit(2)
    c.rx(ql.Param("a"), 0)
    return qasm.dumps(c)


CASES = [  # (tool, args, code, words in the suggestion)
    ("run", {"circuit": "qreg q[2];\nfoo q[0];", "observable": "Z0"}, "circuit_invalid", "circuit_validate"),
    ("plan", {"circuit": {"num_qubits": 1, "ops": [{"gate": "h", "qubits": [3]}]}, "observable": "Z0"},
     "circuit_invalid", "circuit_validate"),
    ("run", {"circuit": BELL}, "nothing_requested", "observable"),
    ("run", {"circuit": BELL, "observable": "Q0"}, "observable_invalid", "Z0 Z1"),
    ("run", {"circuit": BELL, "observable": "Z5"}, "observable_invalid", "qubits 0"),
    ("run", {"circuit": _param_circuit(), "observable": "Z0"}, "params_missing", "params="),
    ("run", {"circuit": BELL, "observable": "Z0", "method": "magic"}, "method_unknown", "auto"),
    ("run", {"circuit": BELL, "shots": 10, "method": "pauliprop"}, "method_unsuitable", "plan"),
    ("run", {"circuit": BELL, "observable": "Z0", "method": "trajectories"}, "method_unsuitable", "depolarizing"),
    ("run", {"circuit": qasm.dumps(ql.random_circuit(36, 2, seed=1)), "shots": 10, "method": "statevector",
             "device": "rtx4090"}, "too_large", "observable"),
    ("sweep", {"circuit": _param_circuit(), "observable": "Z0",
               "axes": [{"param": "b", "start": 0, "stop": 1, "points": 3}]}, "sweep_invalid", "parameter"),
    ("run_get", {"run_id": "0" * 32}, "run_not_found", "runs_query"),
    ("run_annotate", {"run_id": "0" * 32, "note": "x"}, "run_not_found", "runs_query"),
]


@pytest.mark.parametrize("tool, args, code, hint", CASES, ids=[f"{c[0]}-{c[2]}" for c in CASES])
def test_error_has_code_message_and_next_step(tool, args, code, hint, tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    got, message, suggestion = _err(tool, **args)
    assert got == code and message.strip()
    assert hint in suggestion


def test_too_large_quotes_need_and_budget():
    _, message, _ = _err("run", circuit=qasm.dumps(ql.random_circuit(36, 2, seed=1)), shots=10,
                         method="statevector", device="rtx4090")
    assert "GiB" in message
