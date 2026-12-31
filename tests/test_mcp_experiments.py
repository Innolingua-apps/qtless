"""Runs_query, run_get, run_annotate, runs_compare over the experiment store."""
import json
from datetime import datetime, timedelta, timezone

import anyio
import pytest

pytest.importorskip("mcp")

import qtless as ql  # noqa: E402
from qtless import qasm  # noqa: E402


def call(name, **args):
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless.mcp_server import server

    try:
        out = anyio.run(server.call_tool, name, args)
    except ToolError as e:
        raise RuntimeError(str(e)) from e
    return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


def _yesterday_run(home):
    from qtless.store import Store

    s = Store(home)
    r = ql.simulate(ql.random_circuit(4, 3, seed=1), "Z0 Z1", device="cpu", record=s)
    s.add_note(r.run_id, "landscape too flat at p=2, try p=3", author="ai")
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    s.conn.execute("DROP TRIGGER IF EXISTS runs_no_update")  # test only: age the run by a day
    s.conn.execute("UPDATE runs SET created_at = ? WHERE id = ?", (yesterday, r.run_id))
    s.close()
    return r.run_id


def test_find_yesterdays_run_by_note_text_and_add_a_follow_up(home):
    rid = _yesterday_run(home)
    today = call("run", circuit=qasm.dumps(ql.random_circuit(4, 3, seed=2)), observable="Z0", device="cpu", record=True)
    since = (datetime.now(timezone.utc) - timedelta(days=2)).date().isoformat()
    until = datetime.now(timezone.utc).date().isoformat()
    found = call("runs_query", note="too flat", since=since, until=until)["runs"]
    assert [r["id"] for r in found] == [rid]
    assert call("runs_query", note="too flat", since=until)["runs"] == []
    call("run_annotate", run_id=rid, note="p=3 fixed it", tags=["qaoa"], derived_from=None)
    call("run_annotate", run_id=today["run_id"], note="follow-up of yesterday", derived_from=rid)
    got = call("run_get", run_id=rid)
    assert [n["text"] for n in got["notes"]] == ["landscape too flat at p=2, try p=3", "p=3 fixed it"]
    assert got["notes"][1]["author"] == "ai" and "qaoa" in got["tags"]
    assert isinstance(got["exactness"], dict) and got["expectation"] is not None
    assert today["run_id"][:8] in got["thread"]  # the thread names runs by short id
    assert call("runs_query", tag="qaoa")["runs"][0]["id"] == rid


def test_compare_two_runs(home):
    a = call("run", circuit=qasm.dumps(ql.random_circuit(4, 3, seed=1)), observable="Z0", device="cpu", record=True)
    b = call("run", circuit=qasm.dumps(ql.random_circuit(4, 3, seed=1)), observable="Z0", device="cpu",
             method="mps", record=True)
    out = call("runs_compare", a=a["run_id"], b=b["run_id"])
    assert any(row["field"] == "method" for row in out["rows"]) and "difference" in out["table"]


def test_unknown_run_is_a_clear_error(home):
    with pytest.raises(RuntimeError, match="no run"):
        call("run_get", run_id="0" * 32)
