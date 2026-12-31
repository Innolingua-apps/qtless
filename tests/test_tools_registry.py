"""The in-process tool registry."""
import re

import anyio
import pytest

pytest.importorskip("mcp")

from typing import Annotated  # noqa: E402

from mcp.server.mcpserver import Context  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from pydantic import Field  # noqa: E402

from qtless.tools import Registry, ToolResult  # noqa: E402


def _reg():
    r = Registry()

    @r.tool(description="Add two numbers.")
    def add(a: Annotated[int, Field(description="first")], b: int = 1) -> dict:
        return {"sum": a + b}

    @r.tool(description="Fails the way a tool reports a mistake.")
    def refuse() -> dict:
        raise ToolError("[bad_thing] that is not allowed\nNext: do the other thing")

    @r.tool(description="Crashes.")
    def crash() -> dict:
        raise RuntimeError("boom")

    @r.tool(description="Reports progress.")
    async def slow(n: int, ctx: Context | None = None) -> dict:
        if ctx is not None:
            for i in range(n):
                await ctx.report_progress(float(i + 1), float(n))
        return {"n": n}

    return r


def test_specs_carry_name_description_and_schema():
    r = _reg()
    add = r.get("add")
    assert [s.name for s in r.specs()] == ["add", "refuse", "crash", "slow"]
    assert add.description == "Add two numbers."
    assert add.parameters["properties"]["a"]["description"] == "first"
    assert add.parameters["required"] == ["a"]
    assert "ctx" not in r.get("slow").parameters["properties"]


def test_a_call_returns_the_tool_data():
    assert anyio.run(_reg().call, "add", {"a": 2, "b": 3}) == ToolResult(ok=True, data={"sum": 5})


def test_a_tool_error_is_an_error_result_without_the_sdk_prefix():
    res = anyio.run(_reg().call, "refuse", {})
    assert not res.ok and res.error == "[bad_thing] that is not allowed\nNext: do the other thing"


def test_bad_arguments_are_an_error_result_naming_the_field():
    res = anyio.run(_reg().call, "add", {"a": "two"})
    assert not res.ok and "Error executing tool" not in res.error
    assert res.error.startswith("[invalid_arguments] add: a: ") and "\nNext: " in res.error


def test_bad_arguments_read_code_message_and_next_step():
    res = anyio.run(_reg().call, "add", {"b": "two"})
    m = re.fullmatch(r"\[invalid_arguments\] (.+)\nNext: (.+)", res.error, re.S)
    assert m and "a: " in m.group(1) and "b: " in m.group(1) and "pydantic" not in res.error


def test_bad_arguments_through_mcp_read_code_and_next_step():
    from qtless.mcp_server import server

    with pytest.raises(ToolError) as ei:
        anyio.run(server.call_tool, "plan", {"circuit": 5})
    text = str(ei.value).removeprefix("Error executing tool plan: ")
    assert re.fullmatch(r"\[invalid_arguments\] plan: circuit: .+\nNext: .+", text, re.S), text


def test_no_arguments_are_an_empty_set():
    res = anyio.run(_reg().call, "add", None)
    assert not res.ok and res.error.startswith("[invalid_arguments] add: a: ")
    assert anyio.run(_reg().call, "refuse", None).error.startswith("[bad_thing]")


def test_a_tool_may_log_through_its_context():
    r = Registry()

    @r.tool(description="Logs.")
    async def chatty(ctx: Context) -> dict:
        await ctx.info("hello")
        await ctx.debug("details")
        await ctx.warning("careful")
        return {"ok": True}

    assert anyio.run(r.call, "chatty", {}).data == {"ok": True}


def test_specs_hand_out_a_copy_of_the_schema():
    r = _reg()
    r.specs()[0].parameters["properties"].clear()
    r.get("add").parameters["required"] = []
    assert set(r.get("add").parameters["properties"]) == {"a", "b"}
    assert r.specs()[0].parameters["required"] == ["a"]


def test_a_crash_is_an_error_result():
    res = anyio.run(_reg().call, "crash", {})
    assert not res.ok and res.error.startswith("[internal_error]")


def test_a_crash_is_logged_with_its_traceback(caplog):
    with caplog.at_level("ERROR", logger="qtless.tools"):
        anyio.run(_reg().call, "crash", {})
    rec = [r for r in caplog.records if "crash" in r.getMessage()]
    assert rec and rec[0].exc_info is not None and "boom" in caplog.text


def test_an_unknown_tool_is_an_error_result():
    res = anyio.run(_reg().call, "nope", {})
    assert not res.ok and res.error.startswith("[unknown_tool]")


def test_progress_reaches_the_callback():
    seen = []
    res = anyio.run(lambda: _reg().call("slow", {"n": 3}, progress=lambda d, t: seen.append((d, t))))
    assert res.ok and res.data == {"n": 3} and seen == [(1.0, 3.0), (2.0, 3.0), (3.0, 3.0)]


def test_a_name_registered_twice_is_refused():
    r = Registry()

    def same() -> dict:
        return {}

    r.tool(description="x")(same)
    with pytest.raises(ValueError, match="twice"):
        r.tool(description="y")(same)


def test_mcp_serves_exactly_the_registry():
    from qtless.mcp_server import server
    from qtless.tools import registry

    listed = anyio.run(server.list_tools)
    assert [t.name for t in listed] == [s.name for s in registry.specs()]
    for t, s in zip(listed, registry.specs()):
        assert t.description == s.description and t.input_schema == s.parameters


def test_mcp_server_does_not_reexport_tools_names():
    from qtless import mcp_server

    for name in ("METHODS", "run", "sweep", "load_circuit", "project_summary", "CircuitError",
                 "Fail", "_tool_error", "diagram"):
        assert not hasattr(mcp_server, name), name
    assert {"main", "server", "HTTP_PORT"} <= set(vars(mcp_server))


def test_statevector_and_spend_do_not_reexport():
    from qtless import statevector
    from qtless.ai import spend

    for name in ("CHUNK", "_parity", "apply_batched", "apply_inplace", "apply_reshape",
                 "pauli_apply_phase"):
        assert not hasattr(statevector, name), name
    for name in ("ConfigError", "load_config"):
        assert not hasattr(spend, name), name


def test_mcp_server_names_what_it_imports_from_tools():
    import inspect

    from qtless import mcp_server

    assert "import *" not in inspect.getsource(mcp_server)


def test_a_real_tool_in_process_matches_mcp():
    import json

    from qtless.mcp_server import server
    from qtless.tools import registry

    circ = "OPENQASM 2.0; include \"qelib1.inc\"; qreg q[2]; h q[0]; cx q[0],q[1];"
    mine = anyio.run(registry.call, "circuit_describe", {"circuit": circ})
    theirs = anyio.run(server.call_tool, "circuit_describe", {"circuit": circ})
    data = theirs.structured_content or json.loads(theirs.content[0].text)
    assert mine.ok and mine.data == data


def test_a_job_tool_runs_in_process_with_progress(tmp_path, monkeypatch):
    from qtless.tools import registry

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    circ = "OPENQASM 2.0; include \"qelib1.inc\"; qreg q[2]; h q[0]; cx q[0],q[1];"
    res = anyio.run(registry.call, "run", {"circuit": circ, "observable": "Z0 Z1"})
    assert res.ok and abs(res.data["expectation"] - 1.0) < 1e-6
    seen = []
    grid = "OPENQASM 2.0; include \"qelib1.inc\"; qreg q[2]; rx(a) q[0]; ry(b) q[1];"
    axes = [{"param": "a", "start": 0, "stop": 3, "points": 12}, {"param": "b", "start": 0, "stop": 3, "points": 12}]
    res = anyio.run(lambda: registry.call("sweep", {"circuit": grid, "observable": "Z0", "axes": axes},
                                          progress=lambda d, t: seen.append((d, t))))
    assert res.ok and seen and seen[-1][0] == seen[-1][1]


def test_a_tool_mistake_in_process_reads_code_and_next_step():
    from qtless.tools import registry

    res = anyio.run(registry.call, "circuit_describe", {"circuit": "OPENQASM 2.0; qreg q[1]; nosuch q[0];"})
    assert not res.ok and res.error.startswith("[circuit_invalid]") and "\nNext: " in res.error


def test_a_job_control_cancels_the_running_job_and_keeps_the_run(tmp_path, monkeypatch):
    import re
    import threading
    import time

    import qtless as ql
    from qtless import qasm, tools
    from qtless.store import Store

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    slow = qasm.dumps(ql.random_circuit(14, 400, seed=1))
    ctl = tools.JobControl()

    def cancel_when_running():
        while not ctl.running:
            time.sleep(0.02)
        ctl.cancel.set()

    threading.Thread(target=cancel_when_running, daemon=True).start()

    async def go():
        tools.job_control.set(ctl)
        return await tools.registry.call("run", {"circuit": slow, "observable": "Z0", "method": "mps", "max_bond": 64,
                                                 "device": "cpu", "project": "p", "timeout_s": 120})

    res = anyio.run(go)
    assert not res.ok and re.search(r"\[cancelled\].*stored as [0-9a-f]{32}", res.error, re.S)
    (row,) = Store(tmp_path).runs()
    assert row["kind"] == "stopped" and not ctl.running and not ctl.cancel.is_set()


def test_a_circuit_root_confines_file_circuits(tmp_path):
    from qtless import tools

    (tmp_path / "bell.qasm").write_text('OPENQASM 2.0; include "qelib1.inc"; qreg q[2]; h q[0]; cx q[0],q[1];')

    async def describe(root, path):
        tools.circuit_root.set(root)
        return await tools.registry.call("circuit_describe", {"circuit": {"path": path}})

    assert anyio.run(describe, tmp_path, "bell.qasm").ok
    res = anyio.run(describe, tmp_path / "sub", "../bell.qasm")
    assert not res.ok and "outside" in res.error


def test_a_cancel_while_the_gpu_lock_is_taken_is_not_lost(tmp_path, monkeypatch):
    """A cancel can land after the wait for the GPU began (running is set) but before the job
    starts; the job must still stop, not run to its timeout."""
    import qtless as ql
    from qtless import jobs, qasm, tools

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    ctl = tools.JobControl()
    real = jobs.GPU.acquire

    def acquire(*a, **kw):
        got = real(*a, **kw)
        if got:
            ctl.cancel.set()  # the person pressed Stop just as the lock was taken
        return got

    monkeypatch.setattr(jobs.GPU, "acquire", acquire)

    async def go():
        tools.job_control.set(ctl)
        return await tools.registry.call("run", {"circuit": qasm.dumps(ql.random_circuit(14, 400, seed=1)),
                                                 "observable": "Z0", "method": "mps", "max_bond": 64,
                                                 "device": "cpu", "timeout_s": 30})

    res = anyio.run(go)
    assert not res.ok and res.error.startswith("[cancelled]"), res.error[:120]
