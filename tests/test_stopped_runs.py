"""A recorded run that times out or is cancelled is kept, with how far it got."""
import json

import anyio
import pytest

import qtless as ql
from qtless import jobs
from qtless.store import Store


def _slow():
    return ql.random_circuit(14, 400, seed=1)


def test_timed_out_recorded_run_is_stored_as_stopped(tmp_path):
    s = Store(tmp_path)
    job = jobs.Job(timeout=0.2)
    with pytest.raises(jobs.TimedOut) as err:
        job.run(lambda: ql.simulate(_slow(), "Z0", method="mps", max_bond=64, device="cpu", record=s))
    rid = err.value.run_id
    (row,) = s.runs()
    assert row["id"] == rid and row["kind"] == "stopped" and row["expectation"] is None
    info = s.result(rid)["info"]["stopped"]
    assert info["reason"] == "timed_out" and 0 <= info["progress"][0] < info["progress"][1]
    assert rid in [r["id"] for r in s.runs(method="mps")]


def test_unrecorded_stop_stores_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    with pytest.raises(jobs.TimedOut) as err:
        jobs.Job(timeout=0.2).run(lambda: ql.simulate(_slow(), "Z0", method="mps", max_bond=64, device="cpu"))
    assert err.value.run_id is None and Store(tmp_path).runs() == []


def test_mcp_timeout_names_the_stored_attempt(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless import qasm
    from qtless.mcp_server import server

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    with pytest.raises(ToolError, match=r"\[timed_out\].*stored as run [0-9a-f]{32}"):
        anyio.run(server.call_tool, "run", {"circuit": qasm.dumps(_slow()), "observable": "Z0", "method": "mps",
                                            "max_bond": 64, "device": "cpu", "record": True, "timeout_s": 0.2})
    (row,) = Store(tmp_path).runs()
    assert row["kind"] == "stopped"
    assert json.loads(json.dumps(row))  # summary rows stay JSON-serialisable
