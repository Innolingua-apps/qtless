"""Projects and their runs."""
import sqlite3

import pytest

import qtless as ql
from qtless import store


def _run(s):
    c = ql.Circuit(1).h(0)
    return s.add_run(c, ql.simulate(c, shots=4, seed=1), shots=4, seed=1)


def test_v3_store_migrates_to_v4_with_runs_intact(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(store, "SCHEMA_VERSION", 3)
        s = store.Store(tmp_path)
        rid = _run(s)
        assert s.version == 3
        s.close()
    s = store.Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION
    assert s.get_run(rid)["id"] == rid
    assert s.projects() == []


def test_create_and_duplicate(tmp_path):
    s = store.Store(tmp_path)
    s.create_project("vqe", "find ground state")
    with pytest.raises(ValueError, match="vqe"):
        s.create_project("vqe", "again")
    ps = s.projects()
    assert [p["name"] for p in ps] == ["vqe"] and ps[0]["goal"] == "find ground state"


def test_membership(tmp_path):
    s = store.Store(tmp_path)
    s.create_project("p", "g")
    r1, r2 = _run(s), _run(s)
    s.add_to_project("p", r1)
    s.add_to_project("p", r2)
    s.add_to_project("p", r1)  # idempotent
    assert s.project("p")["runs"] == [r1, r2]
    with pytest.raises(ValueError, match="nope"):
        s.add_to_project("nope", r1)
    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        s.add_to_project("p", "no-such-run")


def test_notes_and_open_questions(tmp_path):
    s = store.Store(tmp_path)
    s.create_project("p", "g")
    s.project_note("p", "why slow?", kind="question", author="ai")
    s.project_note("p", "is it exact?", kind="question")
    s.project_note("p", "it is memory bound", kind="conclusion")
    s.project_note("p", "what about GPU?", kind="question")
    s.project_note("p", "just a note")
    d = s.project("p")
    assert [n["kind"] for n in d["notes"]] == ["question", "question", "conclusion", "question", "note"]
    assert d["notes"][0]["author"] == "ai" and d["notes"][4]["author"] == "human"
    assert [q["text"] for q in d["open_questions"]] == ["what about GPU?"]
    with pytest.raises(ValueError):
        s.project_note("p", "x", kind="bogus")
    with pytest.raises(ValueError):
        s.project_note("p", "x", author="bot")
    with pytest.raises(ValueError):
        s.project_note("nope", "x")


def test_unknown_project(tmp_path):
    with pytest.raises(KeyError):
        store.Store(tmp_path).project("nope")
