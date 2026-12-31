"""Store schema v9: search runs, run ids on candidates, review stamps on decisions."""
import sqlite3

import pytest

from qtless import store

SETTING = dict(goal="beat QAOA", suite="3reg-small", p=1, protocol_id="proto1", model="anthropic:claude-x",
               effort="high", max_dollars=2.0, max_hours=2.0, max_rounds=10, stall_rounds=3)


def _store(tmp_path, *projects):
    s = store.Store(tmp_path)
    for name in projects or ("p",):
        s.create_project(name)
    return s


def test_a_run_goes_from_queued_to_finished(tmp_path):
    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    r = s.search_run(rid)
    assert r["status"] == "queued" and r["project"] == "p" and r["rounds"] == 0 and r["spend"] == 0
    assert {k: r[k] for k in SETTING} == SETTING
    assert r["notes"] == [] and r["started_at"] is None and r["ended_at"] is None and r["stop_requested"] is False

    got = s.claim_search_run(rid)
    assert got["id"] == rid and got["status"] == "running" and got["started_at"]
    assert s.claim_search_run(rid) is None  # already claimed

    s.update_search_run(rid, rounds=1, spend=0.25)
    assert s.add_round_note(rid, "tried warm starts") == 1
    assert s.add_round_note(rid, "tried layer fidelity") == 2
    s.update_search_run(rid, stop_requested=True)
    s.update_search_run(rid, status="finished", stop_reason="agent finished", report="kept one")
    r = s.search_run(rid)
    assert (r["status"], r["rounds"], r["spend"], r["stop_reason"], r["report"]) == \
        ("finished", 1, 0.25, "agent finished", "kept one")
    assert r["notes"] == ["tried warm starts", "tried layer fidelity"] and r["stop_requested"] is True
    assert r["ended_at"] >= r["started_at"]


def test_claim_without_an_id_takes_the_oldest_queued_run(tmp_path):
    s = _store(tmp_path, "a", "b")
    first = s.add_search_run("a", **SETTING)
    second = s.add_search_run("b", **SETTING)
    assert s.claim_search_run()["id"] == first
    assert s.claim_search_run()["id"] == second
    assert s.claim_search_run() is None


def test_one_queued_or_running_run_per_project(tmp_path):
    s = _store(tmp_path, "p", "q")
    rid = s.add_search_run("p", **SETTING)
    with pytest.raises(ValueError, match=rid):
        s.add_search_run("p", **SETTING)
    s.claim_search_run(rid)
    with pytest.raises(ValueError, match="running"):
        s.add_search_run("p", **SETTING)
    s.add_search_run("q", **SETTING)  # another project is unaffected
    s.update_search_run(rid, status="stopped", stop_reason="stop requested")
    s.add_search_run("p", **SETTING)  # allowed again once the run ended


def test_the_one_run_rule_holds_across_connections(tmp_path):
    s = _store(tmp_path)
    s.add_search_run("p", **SETTING)
    other = sqlite3.connect(s.path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            other.execute("INSERT INTO search_runs (id, project_id, goal, suite, p, protocol_id, model, effort, "
                          "max_dollars, max_hours, max_rounds, stall_rounds, status, created_at) "
                          "SELECT 'x', id, 'g', 's', 1, 'pr', 'm', 'e', 1, 1, 1, 1, 'queued', 'now' FROM projects")
    finally:
        other.close()


def test_an_ended_run_stays_ended(tmp_path):
    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    with pytest.raises(ValueError, match="queued"):
        s.update_search_run(rid, status="queued")
    s.update_search_run(rid, status="failed", stop_reason="two failed rounds")
    for status in ("running", "finished", "queued"):
        with pytest.raises(ValueError, match="failed"):
            s.update_search_run(rid, status=status)
    assert s.claim_search_run(rid) is None


def test_bad_updates_and_unknown_runs(tmp_path):
    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    with pytest.raises(ValueError, match="goal"):
        s.update_search_run(rid, goal="other")
    with pytest.raises(ValueError, match="status"):
        s.update_search_run(rid, status="paused")
    for call in (lambda: s.search_run("nope"), lambda: s.update_search_run("nope", rounds=1),
                 lambda: s.add_round_note("nope", "x")):
        with pytest.raises(KeyError, match="nope"):
            call()
    with pytest.raises(ValueError, match="no project"):
        s.add_search_run("missing", **SETTING)


def test_runs_list_newest_first_and_by_project(tmp_path):
    s = _store(tmp_path, "a", "b")
    one = s.add_search_run("a", **SETTING)
    s.update_search_run(one, status="stopped")
    two = s.add_search_run("b", **SETTING)
    three = s.add_search_run("a", **SETTING)
    assert [r["id"] for r in s.search_runs()] == [three, two, one]
    assert [r["id"] for r in s.search_runs("a")] == [three, one]


def _candidate_with_decision(s, run_id=None):
    s.add_recipe("r1", '{"recipe": 1}')
    cid = s.add_candidate("p", "c1", "r1", None, "ai", "why", search_run=run_id)
    did = s.add_decision(cid, "keep", "better", ["e1"], {"verdict": "keep"}, "ai")
    return cid, did


def test_candidates_carry_the_run_that_proposed_them(tmp_path):
    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    _candidate_with_decision(s, run_id=rid)
    s.add_candidate("p", "c2", "r1", None, "human", "mine")
    assert [(c["name"], c["search_run"]) for c in s.candidates("p")] == [("c1", rid), ("c2", None)]


def test_a_decision_is_reviewed_once(tmp_path):
    s = _store(tmp_path)
    _, did = _candidate_with_decision(s)
    d = s.candidates("p")[0]["decisions"][0]
    assert (d["id"], d["reviewed_by"], d["reviewed_at"]) == (did, None, None)
    got = s.review_decision(did, "human")
    assert got["id"] == did and got["reviewed_by"] == "human" and got["reviewed_at"]
    d = s.candidates("p")[0]["decisions"][0]
    assert (d["reviewed_by"], d["reviewed_at"], d["verdict"]) == ("human", got["reviewed_at"], "keep")
    with pytest.raises(ValueError, match="already reviewed"):
        s.review_decision(did, "human")
    with pytest.raises(sqlite3.DatabaseError, match="already reviewed"):
        s.conn.execute("UPDATE candidate_decisions SET reviewed_by = 'x' WHERE id = ?", (did,))
    with pytest.raises(KeyError, match="999"):
        s.review_decision(999, "human")


def test_decisions_stay_append_only_apart_from_the_review(tmp_path):
    s = _store(tmp_path)
    _, did = _candidate_with_decision(s)
    for sql in ("UPDATE candidate_decisions SET verdict = 'discard'", "UPDATE candidate_decisions SET reason = 'x'",
                "UPDATE candidate_decisions SET evidence = '[]', reviewed_by = 'h'",
                "DELETE FROM candidate_decisions", "UPDATE candidates SET search_run = 'x'",
                "UPDATE candidate_decisions SET search_run = 'x'"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            s.conn.execute(sql)


def test_v8_store_migrates_to_v9_with_candidates_and_decisions_intact(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(store, "SCHEMA_VERSION", 8)
        s = store.Store(tmp_path)
        s.create_project("p")
        s.add_recipe("r1", '{"recipe": 1}')
        cid = s.conn.execute("INSERT INTO candidates (project_id, name, recipe, parent, author, rationale, "
                             "created_at) VALUES (1, 'c1', 'r1', NULL, 'ai', 'why', 'x')").lastrowid
        s.conn.execute("INSERT INTO candidate_decisions (candidate, verdict, reason, evidence, suggested, author, "
                       "created_at) VALUES (?, 'keep', 'better', '[\"e1\"]', '{}', 'ai', 'x')", (cid,))
        assert s.version == 8
        s.close()
    s = store.Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION >= 9
    [c] = s.candidates("p")
    assert c["search_run"] is None and c["decisions"][0]["search_run"] is None and c["rationale"] == "why"
    [d] = c["decisions"]
    assert (d["verdict"], d["evidence"], d["reviewed_by"], d["reviewed_at"]) == ("keep", ["e1"], None, None)
    assert s.search_runs() == []


def test_search_add_candidate_tags_the_run(tmp_path):
    from qtless import search
    from qtless.recipe import QAOA

    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    assert search.add_candidate(s, "p", "qaoa", QAOA, rationale="baseline", search_run=rid)["search_run"] == rid
    assert search.add_candidate(s, "p", "mine", QAOA, rationale="by hand", author="human")["search_run"] is None


def test_a_decision_records_the_run_that_made_it(tmp_path):
    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    cid, _ = _candidate_with_decision(s)  # a human's candidate, decided outside any run
    s.add_decision(cid, "discard", "worse on held-out", ["e2"], {"verdict": "discard"}, "ai", search_run=rid)
    assert [d["search_run"] for d in s.candidates("p")[0]["decisions"]] == [None, rid]


def test_only_a_claim_starts_a_run(tmp_path):
    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    with pytest.raises(ValueError, match="claim"):
        s.update_search_run(rid, status="running")
    assert s.search_run(rid)["status"] == "queued"


# -- edge cases
def test_a_bad_search_run_is_not_read_as_a_name_clash(tmp_path):
    s = _store(tmp_path)
    s.add_recipe("r1", '{"recipe": 1}')
    s.add_candidate("p", "c1", "r1", None, "ai", "why")
    with pytest.raises(ValueError, match="already exists"):
        s.add_candidate("p", "c1", "r1", None, "ai", "why")
    with pytest.raises(ValueError, match="no search run") as e:
        s.add_candidate("p", "c2", "r1", None, "ai", "why", search_run="nope")
    assert "already exists" not in str(e.value)


def test_search_add_candidate_refuses_a_run_of_another_project(tmp_path):
    from qtless import search
    from qtless.recipe import QAOA

    s = _store(tmp_path, "p", "q")
    rid = s.add_search_run("q", **SETTING)
    with pytest.raises(search.SearchError, match="search_run|run"):
        search.add_candidate(s, "p", "qaoa", QAOA, rationale="baseline", search_run=rid)
    assert s.candidates("p") == []


def test_updating_a_run_with_no_fields_is_a_no_op(tmp_path):
    s = _store(tmp_path)
    rid = s.add_search_run("p", **SETTING)
    before = s.search_run(rid)
    s.update_search_run(rid)
    assert s.search_run(rid) == before


def test_review_needs_a_reviewer_and_either_column_locks_it(tmp_path):
    s = _store(tmp_path)
    _, did = _candidate_with_decision(s)
    for bad in (None, "", "  "):
        with pytest.raises(ValueError, match="by"):
            s.review_decision(did, bad)
    assert s.candidates("p")[0]["decisions"][0]["reviewed_by"] is None
    s.conn.execute("UPDATE candidate_decisions SET reviewed_by = 'x' WHERE id = ?", (did,))  # by alone locks it
    with pytest.raises(sqlite3.DatabaseError, match="already reviewed"):
        s.conn.execute("UPDATE candidate_decisions SET reviewed_at = 'now' WHERE id = ?", (did,))
