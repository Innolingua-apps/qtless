"""qtless.tools is a package: one module per concern, every public name reachable from the
package, and circuits loading without mcp (the web server needs that; mcp is an extra)."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "qtless" / "tools"
MODULES = ("core", "jobs_async", "circuits", "sim", "projects", "search_tools")


def test_one_module_per_concern():
    assert (PKG / "__init__.py").is_file()
    for m in MODULES:
        assert (PKG / f"{m}.py").is_file(), m
    assert not (PKG.parent / "tools.py").exists()
    packages = re.search(r"^packages = \[(.*)\]", (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    assert '"qtless.tools"' in packages


def test_circuits_load_without_mcp():
    """api_chat_qasm loads circuits on a server with no mcp installed: neither the package nor
    the circuits module imports it (sys.modules[name] = None makes the import fail)."""
    code = ("import sys; sys.modules['mcp'] = None\n"
            "from qtless.tools import CircuitError, load_circuit\n"
            "from qtless.tools.circuits import diagram\n"
            "c = load_circuit('OPENQASM 2.0; include \"qelib1.inc\"; qreg q[2]; h q[0]; cx q[0], q[1];')\n"
            "print(c.num_qubits, 'mcp' in sys.modules and sys.modules['mcp'] is not None)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["2", "False"]


def test_the_package_exports_the_registry_and_every_tool():
    pytest.importorskip("mcp")
    from qtless import tools
    from qtless.tools import (  # noqa: F401 - the names the rest of qtless imports from the package
        INSTRUCTIONS,
        METHODS,
        CircuitError,
        Fail,
        JobControl,
        Registry,
        ToolResult,
        ToolSpec,
        argument_error,
        circuit_root,
        diagram,
        job_control,
        load_circuit,
        project_summary,
        registry,
        review_channel,
        run,
        search_run,
        sweep,
    )
    names = [s.name for s in registry.specs()]
    assert {"info", "run", "sweep", "project_summary", "search_start", "runs_compare"} <= set(names)
    for name in names:  # the server's /api/search routes and bench scripts reach tools as package attributes
        assert callable(getattr(tools, name)), name
    assert tools.WORKER_HERE is False
    assert tools.sim.run is run and tools.circuits.load_circuit is load_circuit
