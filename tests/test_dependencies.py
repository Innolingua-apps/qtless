"""The reverse dependencies the refactor cut: ai/ and tools.circuits import no server, tools or store;
the store's formatters are public in fmt.py; the server asks the store instead of running SQL."""
import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "qtless"


def _qtless_modules_after(code: str) -> set[str]:
    """The qtless modules a fresh interpreter has imported after running `code`."""
    code += "\nimport sys; print(' '.join(sorted(m for m in sys.modules if m.startswith('qtless'))))"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    return set(out.stdout.split())


def test_ai_is_a_leaf_package():
    mods = _qtless_modules_after("import qtless.ai.loop, qtless.ai.spend, qtless.ai.config")
    assert not {"qtless.tools", "qtless.store", "qtless.server"} & mods, sorted(mods)
    assert "qtless.jobs" in mods  # JobControl and job_control come from there


def test_circuits_draw_without_the_server():
    mods = _qtless_modules_after(
        "from qtless.tools import circuits\n"
        "c = circuits.load_circuit('OPENQASM 2.0; include \"qelib1.inc\"; qreg q[2]; rz(pi/2) q[0]; cx q[0], q[1];')\n"
        "assert 'π/2' in circuits.diagram(c), circuits.diagram(c)")
    assert "qtless.server" not in mods


def test_jobcontrol_lives_in_jobs():
    from qtless import jobs, tools
    assert tools.JobControl is jobs.JobControl and tools.job_control is jobs.job_control


def test_usage_keys_live_in_ai_spend():
    from qtless import store
    from qtless.ai import spend
    assert spend.USAGE_KEYS == ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
    assert store.USAGE_KEYS is spend.USAGE_KEYS


def test_fmt_holds_the_store_formatters():
    from qtless import evaluate, fmt, store
    assert fmt.obs_text('[[1, {"0": "Z", "1": "Z"}], [0.5, {"2": "X"}]]') == "Z0 Z1 + 0.5*X2"
    assert fmt.obs_text(None) is None
    assert fmt.ex_text('{"kind": "bounded", "bound": 0.001}') == "bounded ±0.001"
    assert fmt.now().endswith("+00:00") and "T" in fmt.now()
    for name in ("_now", "_obs_text", "_ex_text"):
        assert not hasattr(store, name) and not hasattr(evaluate, name), name


def test_store_answers_the_circuit_text_query(tmp_path):
    from qtless import qasm, store
    c = qasm.parse('OPENQASM 2.0; include "qelib1.inc"; qreg q[1]; h q[0];')
    with store.Store(tmp_path) as s:
        h = s.add_circuit(c)
        assert s.circuit_text(h) == qasm.canonical(c)
        with pytest.raises(KeyError):
            s.circuit_text("nope")


def test_server_asks_the_store_and_qasm():
    src = "".join(p.read_text() for p in [SRC / "server.py", *sorted((SRC / "web_routes").glob("*.py"))])
    assert "s.conn.execute" not in src and "_obs_text" not in src and "def _fmt_param" not in src
    assert "def fmt_param" in (SRC / "qasm.py").read_text()


def test_store_imports_its_leaves_at_the_top():
    """qasm, pauli, device and provenance import no store, so the store imports them at module
    level; only api (the whole simulation stack, for rerun alone) stays lazy."""
    tree = ast.parse((SRC / "store.py").read_text())
    lazy = set()
    for f in ast.walk(tree):
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(f):
                if isinstance(n, ast.ImportFrom):
                    lazy.update([n.module] if n.module else [a.name for a in n.names])
    assert lazy <= {"api"}, lazy
