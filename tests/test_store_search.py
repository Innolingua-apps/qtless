"""Store schema v7: the algorithm-search tables."""
import sqlite3

import pytest

import qtless as ql
from qtless import store

TABLES = {"recipes", "suites", "suite_instances", "evaluations", "candidates", "candidate_decisions"}


def _tables(s):
    return {r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_v6_store_migrates_to_v7_with_its_rows_intact(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(store, "SCHEMA_VERSION", 6)
        s = store.Store(tmp_path)
        c = ql.Circuit(1).h(0)
        rid = s.add_run(c, ql.simulate(c, shots=4, seed=1), shots=4, seed=1)
        s.create_project("p", "g")
        assert s.version == 6 and not TABLES & _tables(s)
        s.close()
    s = store.Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION >= 7
    assert TABLES <= _tables(s)
    assert s.get_run(rid)["id"] == rid and [p["name"] for p in s.projects()] == ["p"]


INSTANCES = [
    {"idx": 0, "n": 3, "edges": [[0, 1], [1, 2], [0, 2]], "weights": [1.0, 1.0, 1.0], "optimum": 2.0, "split": "dev"},
    {"idx": 1, "n": 4, "edges": [[0, 1], [1, 2], [2, 3]], "weights": [1.0, 0.5, 1.0], "optimum": 2.5,
     "split": "held_out"},
]
SPEC = {"suite": 1, "name": "tiny", "graphs": {"kind": "edges"}, "weights": "unit", "held_out": 0.5}


def test_a_suite_round_trips(tmp_path):
    s = store.Store(tmp_path)
    s.add_suite("abc", "tiny", SPEC, INSTANCES)
    got = s.suite("tiny")
    assert got["id"] == "abc" and got["name"] == "tiny" and got["spec"] == SPEC and got["created_at"]
    assert got["instances"] == INSTANCES
    assert s.suite("missing") is None
    assert [(x["name"], x["instances"], x["held_out"]) for x in s.suites()] == [("tiny", 2, 1)]


def test_suite_names_are_unique_and_rows_append_only(tmp_path):
    s = store.Store(tmp_path)
    s.add_suite("abc", "tiny", SPEC, INSTANCES)
    with pytest.raises(ValueError, match="tiny"):
        s.add_suite("def", "tiny", SPEC, INSTANCES)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        s.conn.execute("UPDATE suite_instances SET optimum = 3 WHERE idx = 0")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        s.conn.execute("DELETE FROM suites")
