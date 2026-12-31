"""Notebook proposals: op checks, notebook_read, the report the next message carries."""
import json

import anyio
import pytest

from qtless import tools
from qtless.ai.fake import scripted
from qtless.chat import Chats
from qtless.proposals import NotebookTools, check_proposal, read_cells, with_reports
from qtless.store import Store

BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'
RX = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\nrx(theta) q[0];\n'


def snap():
    return {"path": "a.ipynb", "sel": 1, "cells": [
        {"id": "m", "type": "markdown", "source": "# Notes", "qtless": None},
        {"id": "c", "type": "raw", "source": BELL, "qtless": {"kind": "circuit", "params": {}}},
        {"id": "r", "type": "raw", "source": "", "qtless": {"kind": "run", "circuit": "c", "observable": "Z0 Z1",
                                                         "output": {"value": 1.0, "exactness": "exact"}}}]}


def bad(args, match):
    with pytest.raises(ValueError, match=match):
        check_proposal(snap(), args)


def test_a_valid_proposal_is_filled_in():
    p = check_proposal(snap(), {"ops": [
        {"op": "insert", "id": "rx", "after": "r", "kind": "circuit", "source": RX},
        {"op": "insert", "id": "sw", "after": "rx", "kind": "sweep", "circuit": "rx", "observable": "Z0", "param": "theta"},
        {"op": "edit", "id": "r", "shots": 100},
        {"op": "edit", "id": "m", "source": "# Bell and rotation"},
        {"op": "insert", "kind": "markdown", "source": "done"}], "run": ["sw", "r", "sw"], "note": " a sweep "})
    sweep = p["ops"][1]
    assert sweep == {"op": "insert", "id": "sw", "after": "rx", "kind": "sweep", "circuit": "rx", "observable": "Z0",
                     "param": "theta", "start": 0.0, "stop": 3.141592653589793, "points": 21}
    assert p["ops"][2] == {"op": "edit", "id": "r", "shots": 100}
    assert p["ops"][4]["id"] == "new1" and p["ops"][4]["after"] is None
    assert p["run"] == ["sw", "r"] and p["note"] == "a sweep"


def test_ops_are_checked_in_order():
    bad({"ops": []}, "non-empty")
    bad({"ops": [{"op": "move"}]}, "op 1: op must be insert, edit or delete")
    bad({"ops": [{"op": "insert", "kind": "code", "source": ""}]}, "kind must be one of")
    bad({"ops": [{"op": "insert", "id": "c", "kind": "markdown", "source": ""}]}, "'c' is already taken")
    bad({"ops": [{"op": "insert", "kind": "markdown", "source": "x", "after": "zz"}]}, "after: no cell 'zz'")
    bad({"ops": [{"op": "insert", "kind": "circuit", "source": "qreg q[1];\nfoo q[0];"}]}, "does not parse")
    bad({"ops": [{"op": "insert", "kind": "run", "circuit": "m", "observable": "Z0"}]}, "must name a circuit cell")
    bad({"ops": [{"op": "insert", "kind": "run", "circuit": "c", "after": "start", "observable": "Z0"}]},
        "must name a circuit cell")  # a cell uses a circuit above it
    bad({"ops": [{"op": "insert", "kind": "run", "circuit": "c"}]}, "observable, shots, or both")
    bad({"ops": [{"op": "insert", "kind": "sweep", "circuit": "c", "observable": "Z0"}]}, "param must name")
    bad({"ops": [{"op": "insert", "kind": "sweep", "circuit": "c", "observable": "Z0", "param": "t", "points": 1}]},
        "points must be between")
    bad({"ops": [{"op": "edit", "id": "r", "method": "magic"}]}, "method must be one of")
    bad({"ops": [{"op": "edit", "id": "r", "param": "t"}]}, "has no setting 'param'")
    bad({"ops": [{"op": "edit", "id": "r"}]}, "at least one setting")
    bad({"ops": [{"op": "edit", "id": "c", "observable": "Z0"}]}, "takes only source")
    bad({"ops": [{"op": "delete", "id": "c"}]}, "'r' uses this circuit")
    bad({"ops": [{"op": "delete", "id": "r"}, {"op": "edit", "id": "r", "shots": 5}]}, "op 2: no cell 'r'")
    bad({"ops": [{"op": "delete", "id": "m"}], "run": ["m"]}, "run: 'm' is not a run or sweep cell")
    check_proposal(snap(), {"ops": [{"op": "delete", "id": "r"}, {"op": "delete", "id": "c"}]})  # in order: fine
    with pytest.raises(ValueError, match="no notebook is open"):
        check_proposal(None, {"ops": [{"op": "delete", "id": "r"}]})


def test_notebook_read_answers_from_the_snapshot():
    out = read_cells(snap(), ["r"])["cells"]
    assert out == [{"n": 3, "id": "r", "kind": "run", "source": "", "settings": {"circuit": "c", "observable": "Z0 Z1"},
                    "output": {"value": 1.0, "exactness": "exact"}, "stale": False, "error": None}]
    assert [c["id"] for c in read_cells(snap(), None)["cells"]] == ["m", "c", "r"]
    with pytest.raises(ValueError, match="no cell 'x'"):
        read_cells(snap(), ["x"])


def test_the_tools_add_two_and_pass_the_rest_through():
    t = NotebookTools(tools.registry, snap())
    names = [s.name for s in t.specs()]
    assert names[-2:] == ["notebook_read", "notebook_propose"] and "run" in names
    r = anyio.run(t.call, "notebook_propose", {"ops": [{"op": "edit", "id": "r", "shots": 10}], "run": ["r"]})
    assert r.ok and r.data["proposal"].startswith("p") and r.data["proposal"] in t.proposed
    r = anyio.run(t.call, "notebook_propose", {"ops": [{"op": "delete", "id": "nope"}]})
    assert not r.ok and r.error.startswith("[invalid_proposal] op 1: no cell 'nope'")
    r = anyio.run(t.call, "circuit_describe", {"circuit": BELL})
    assert r.ok


def test_reports_go_in_front_of_the_message():
    text = with_reports("next?", [{"proposal": "p1", "status": "applied", "ran": [{"id": "sw", "ok": True},
                                                                                  {"id": "r", "ok": False, "error": "bad"}]},
                                  {"proposal": "p2", "status": "rejected"}, "junk", {"status": "applied"}])
    assert text == "[Proposal p1: applied; ran #sw ok, #r failed: bad.]\n[Proposal p2: rejected.]\nnext?"
    assert with_reports("hi", None) == "hi"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


def test_a_chat_with_a_notebook_proposes_and_hears_back(home):
    c = Chats(home, provider=scripted("propose")).new("ide")
    events = list(c.send("sweep something", notebook=snap()))
    call = next(e for e in events if e["type"] == "tool_call")
    result = next(e for e in events if e["type"] == "tool_result")
    assert call["name"] == "notebook_propose" and not result["error"], result
    data = json.loads(result["text"])
    pid = data["proposal"]
    assert [o["id"] for o in data["ops"]] == ["rx1", "sw1"] and data["run"] == ["sw1"]
    events = list(c.send("how did it go?", notebook=snap(), reports=[{"proposal": pid, "status": "applied",
                                                                       "ran": [{"id": "sw1", "ok": True}]}]))
    text = next(e["text"] for e in events if e["type"] == "text")
    assert text == f"Seen: [Proposal {pid}: applied; ran #sw1 ok.]"
    saved = [e for t in Store(str(home)).chat_turns(c.id) for e in t["events"] if e["type"] == "proposals"]
    assert saved[0]["reports"][0]["proposal"] == pid
    # a chat without a notebook has no notebook tools
    plain = Chats(home, provider=scripted("propose")).new("plain")
    r = next(e for e in plain.send("sweep something") if e["type"] == "tool_result")
    assert r["error"] and "unknown_tool" in r["text"]


def test_an_edit_may_repeat_the_cells_own_kind_but_not_change_it():
    p = check_proposal(snap(), {"ops": [{"op": "edit", "id": "m", "kind": "markdown", "source": "x"}]})
    assert p["ops"][0] == {"op": "edit", "id": "m", "source": "x"}
    bad({"ops": [{"op": "edit", "id": "m", "kind": "circuit", "source": "x"}]}, "kind")


def test_the_result_says_whether_auto_apply_applies_it():
    edit = {"ops": [{"op": "edit", "id": "m", "source": "# New"}]}
    delete = {"ops": [{"op": "delete", "id": "m"}]}

    def status(auto, args):
        s = snap()
        if auto is not None:
            s["auto_apply"] = auto
        return anyio.run(NotebookTools(tools.registry, s).call, "notebook_propose", args).data

    on = status(True, edit)
    assert on["status"].startswith("applied now") and "do not ask the person to apply" in on["next"]
    assert status(True, delete)["status"].startswith("waiting for the person (it deletes a cell")
    for auto in (False, None, "yes"):  # only a real true turns it on
        assert status(auto, edit)["status"] == "waiting for the person (Auto-apply is off)"


def test_the_fake_quotes_the_status(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    c = Chats(tmp_path, provider=scripted("propose")).new("p")
    s = snap()
    s["auto_apply"] = True
    texts = [e["text"] for e in c.send("edit", notebook=s) if e["type"] == "text"]
    assert texts[-1] == "Proposed: applied now (Auto-apply is on)."


def test_a_circuit_takes_symbol_values_checked_against_its_symbols():
    s = snap()
    s["cells"].append({"id": "x", "type": "raw", "source": RX, "qtless": {"kind": "circuit", "params": {"theta": 0.5}}})
    p = check_proposal(s, {"ops": [
        {"op": "insert", "id": "rx", "kind": "circuit", "source": RX, "params": {"theta": 1}},
        {"op": "edit", "id": "x", "params": {"theta": 3.14}},
        {"op": "edit", "id": "c", "source": RX.replace("theta", "gamma"), "params": {"gamma": 0.2}},
        {"op": "edit", "id": "c", "params": {"gamma": 0.3}}]})  # checked against the source edited above
    assert p["ops"][0]["params"] == {"theta": 1.0}
    assert p["ops"][1] == {"op": "edit", "id": "x", "params": {"theta": 3.14}}  # the source stays
    assert p["ops"][3] == {"op": "edit", "id": "c", "params": {"gamma": 0.3}}
    bad({"ops": [{"op": "edit", "id": "c", "params": {"theta": 1}}]}, "no symbol 'theta'; it has none")
    bad({"ops": [{"op": "insert", "kind": "circuit", "source": RX, "params": {"beta": 1}}]}, "its symbols are theta")
    bad({"ops": [{"op": "insert", "kind": "circuit", "source": RX, "params": {"theta": "pi"}}]}, "params.theta must be a number")
    bad({"ops": [{"op": "insert", "kind": "circuit", "source": RX, "params": [1]}]}, "params must be an object")
    bad({"ops": [{"op": "edit", "id": "m", "params": {"theta": 1}}]}, "takes only source; not 'params'")


def test_a_run_cell_given_params_is_told_where_values_live():
    bad({"ops": [{"op": "insert", "kind": "run", "circuit": "c", "observable": "Z0", "params": {"theta": 1}}]},
        r"a run cell takes no params: .*symbol values on its circuit cell; set them with \{op: 'edit', id: 'c'")
    bad({"ops": [{"op": "edit", "id": "r", "params": {"theta": 1}}]}, "<its circuit>")


def test_the_model_is_told_how_symbols_bind():
    from qtless.chat import SYSTEM
    from qtless.outline import notebook_outline
    from qtless.proposals import PROPOSE_DESCRIPTION, PROPOSE_SCHEMA
    assert "run cells use them (a run cell takes no params)" in PROPOSE_DESCRIPTION
    assert "params" in PROPOSE_SCHEMA["properties"]["ops"]["items"]["properties"]
    assert "run cells use those values" in SYSTEM
    s = snap()
    s["cells"][1] = {"id": "c", "type": "raw", "source": RX, "qtless": {"kind": "circuit", "params": {"theta": 0.25}}}
    s["sel"] = 2
    assert "Its circuit, cell [2] (values theta=0.25):" in notebook_outline(s)


def test_the_fake_binds_a_symbol(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    c = Chats(tmp_path, provider=scripted("propose")).new("p")
    calls = [e for e in c.send("bind theta", notebook=snap()) if e["type"] == "tool_result"]
    ops = json.loads(calls[-1]["text"])["ops"]
    assert ops[0]["params"] == {"theta": 3.14159} and ops[1]["kind"] == "run"
