"""Search run tools:
start, status, stop and review through the MCP server, and the store support for review."""
import json

import anyio
import pytest

from qtless import search, store, tools
from qtless.recipe import QAOA

TINY = {"suite": 1, "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 6]}, "held_out": 0.5}
MA = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
      "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"},
                {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(tmp_path / "ai.toml"))  # the built-in defaults
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-used")  # search_start checks a key exists
    return tmp_path


def _setting(s, **over) -> dict:
    from qtless import evaluate

    return {"goal": "g", "suite": "tiny", "p": 1, "protocol_id": evaluate.protocol_id(None),
            "model": "anthropic:claude-sonnet-5-5", "effort": "medium", "max_dollars": 2.0, "max_hours": 2.0,
            "max_rounds": 10, "stall_rounds": 3, **over}


def _decided(s, project="p", run=None, name="qaoa", recipe=QAOA, verdict="keep", author="ai") -> dict:
    """A candidate with one decision (evaluated on the tiny suite), tagged with `run`."""
    from qtless import evaluate, suites

    try:
        suites.get(s, "tiny")
    except suites.SuiteError:
        suites.create(s, TINY)
    if project not in [p["name"] for p in s.projects()]:
        s.create_project(project)
    search.add_candidate(s, project, name, recipe, rationale="r", search_run=run)
    ev = evaluate.evaluate(s, recipe, "tiny", 1, "dev")["id"]
    return search.decide(s, project, name, verdict, "because", [ev], author=author, search_run=run)["decision"]


# -- Task 1: store and search support ----------------------------------------------------------
def test_overturn_appends_the_opposite_human_decision_and_stamps_the_agents():
    s = store.Store()
    s.create_project("p")
    rid = s.add_search_run("p", **_setting(s))
    d = _decided(s, run=rid)
    out = search.overturn(s, "p", d["id"], "held-out says otherwise")
    assert (out["decision"]["verdict"], out["decision"]["author"]) == ("discard", "human")
    assert out["decision"]["evidence"] == d["evidence"] and out["decision"]["reason"] == "held-out says otherwise"
    ds = search.candidate(s, "p", "qaoa")["decisions"]
    assert [x["author"] for x in ds] == ["ai", "human"] and ds[0]["reviewed_by"] == "human"
    assert search.candidate(s, "p", "qaoa")["status"] == "discard"


def test_a_reviewed_decision_cannot_be_overturned_and_nothing_is_appended():
    s = store.Store()
    s.create_project("p")
    rid = s.add_search_run("p", **_setting(s))
    d = _decided(s, run=rid)
    s.review_decision(d["id"], "human")
    with pytest.raises(ValueError):
        search.overturn(s, "p", d["id"], "no")
    assert len(search.candidate(s, "p", "qaoa")["decisions"]) == 1


def test_to_review_counts_the_runs_unreviewed_ai_decisions():
    s = store.Store()
    s.create_project("p")
    s.create_project("q")
    rid = s.add_search_run("p", **_setting(s))
    other = s.add_search_run("q", **_setting(s))
    a = _decided(s, run=rid)
    _decided(s, run=rid, name="ma", recipe=MA, verdict="discard")
    _decided(s, project="q", run=other)
    _decided(s, name="mine", recipe=MA, author="human")  # no run
    assert s.to_review(rid) == 2
    s.review_decision(a["id"], "human")
    assert s.to_review(rid) == 1 and s.to_review(other) == 1


# -- Task 2: search_start, search_status, search_stop --------------------------------------------
def _call(name, args):
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless.mcp_server import server

    async def go():
        try:
            out = await server.call_tool(name, args)
        except ToolError as e:
            return {"error": str(e)}
        return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)

    return anyio.run(go)


def _err(out, code):
    assert "error" in out, out
    assert f"[{code}] " in out["error"] and "\nNext: " in out["error"], out["error"]
    return out["error"]


def _tiny():
    from qtless import suites

    s = store.Store()
    suites.create(s, TINY)
    return s


def test_start_queues_a_run_with_the_defaults():
    from qtless import evaluate

    out = _call("search_start", {"project": "new"})
    assert out["status"] == "queued" and out["project"] == "new"
    assert (out["goal"], out["suite"], out["p"]) == ("find a recipe that beats QAOA on MaxCut at the same depth",
                                                    "3reg-small", 1)
    assert (out["max_dollars"], out["max_hours"], out["max_rounds"], out["stall_rounds"]) == (2.0, 2.0, 10, 3)
    assert (out["model"], out["effort"]) == ("anthropic:claude-sonnet-5-5", "medium")
    assert out["protocol_id"] == evaluate.protocol_id(None)
    assert "qtless-server" in out["note"]
    assert "API key is checked only when the worker starts" in out["note"]  # called outside qtless-server
    assert "queued or running" in _err(_call("search_start", {"project": "new"}), "search_invalid")


def test_start_refuses_a_bad_setting_and_queues_nothing(home):
    _tiny()
    (home / "ai.toml").write_text('[[provider]]\nname = "anthropic"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\n'
                                  '[[provider]]\nname = "local"\nkind = "openai"\nbase_url = "http://127.0.0.1:9/v1"\n'
                                  'key_env = ""\nmodels = ["no-price"]\n')
    _err(_call("search_start", {"project": "p", "suite": "nope"}), "suite_invalid")
    _err(_call("search_start", {"project": "p", "suite": "tiny", "p": 0}), "search_invalid")
    _err(_call("search_start", {"project": "p", "suite": "tiny", "max_dollars": 0}), "search_invalid")
    _err(_call("search_start", {"project": "p", "suite": "tiny", "model": "nobody:x"}), "unknown_model")
    assert "price" in _err(_call("search_start", {"project": "p", "suite": "tiny", "model": "local:no-price"}),
                           "price")
    assert store.Store().search_runs() == []


def test_status_reports_caps_left_the_ranked_table_and_decisions_to_review():
    s = _tiny()
    rid = _call("search_start", {"project": "p", "suite": "tiny", "max_dollars": 1.0, "max_rounds": 4})["id"]
    s.claim_search_run(rid)
    s.update_search_run(rid, rounds=1)
    u = {"input_tokens": 1, "output_tokens": 1}
    s.add_spend(f"search-{rid}-1-abcd", 1, "anthropic", "claude-sonnet-5-5", u, 0.25)
    _decided(s, run=rid)
    out = _call("search_status", {"run": rid})
    left = out["caps_left"]
    assert left["dollars"] == pytest.approx(0.75) and left["rounds"] == 3 and 1.9 < left["hours"] <= 2.0
    assert [r["name"] for r in out["ranked"]["dev"]["rows"]] == ["qaoa"]
    assert out["to_review"] == 1 and "1 decisions to review" in out["review"]
    assert _call("search_status", {"project": "p"})["id"] == rid
    every = _call("search_status", {})["runs"]
    assert [r["id"] for r in every] == [rid] and every[0]["to_review"] == 1


def test_caps_left_are_never_negative():
    s = _tiny()
    rid = _call("search_start", {"project": "p", "suite": "tiny", "max_dollars": 0.1})["id"]
    s.claim_search_run(rid)
    s.add_spend(f"search-{rid}-1-abcd", 1, "anthropic", "claude-sonnet-5-5", {"input_tokens": 1}, 0.5)
    assert _call("search_status", {"run": rid})["caps_left"]["dollars"] == 0


def test_stop_ends_a_queued_run_and_asks_a_running_one():
    s = _tiny()
    a = _call("search_start", {"project": "a", "suite": "tiny"})["id"]
    out = _call("search_stop", {"run": a})
    assert out["status"] == "stopped" and out["report"] and s.search_run(a)["ended_at"]
    b = _call("search_start", {"project": "b", "suite": "tiny"})["id"]
    s.claim_search_run(b)
    out = _call("search_stop", {"run": b})
    assert (out["status"], out["stop_requested"]) == ("running", True)
    assert "ended" in _err(_call("search_stop", {"run": a}), "search_invalid")
    _err(_call("search_stop", {"run": "nope"}), "search_invalid")


def test_a_stop_that_races_a_claim_still_lands(monkeypatch):
    _tiny()
    rid = _call("search_start", {"project": "p", "suite": "tiny"})["id"]
    real = store.Store.stop_queued_run

    def claimed_first(self, run_id, *a):
        store.Store().claim_search_run(run_id)  # the worker, between the read and the stop
        return real(self, run_id, *a)

    monkeypatch.setattr(store.Store, "stop_queued_run", claimed_first)
    out = _call("search_stop", {"run": rid})
    assert (out["status"], out["stop_requested"]) == ("running", True)


# -- Task 3: search_review and project_summary ---------------------------------------------------
def _reviewable():
    """A running run with two agent decisions: qaoa kept, then ma (child of qaoa) discarded."""
    s = _tiny()
    rid = _call("search_start", {"project": "p", "suite": "tiny"})["id"]
    s.claim_search_run(rid)
    _decided(s, run=rid)
    search.add_candidate(s, "p", "ma", MA, rationale="one angle per edge", parent="qaoa", search_run=rid)
    from qtless import evaluate

    ev = evaluate.evaluate(s, MA, "tiny", 1, "dev")["id"]
    search.decide(s, "p", "ma", "discard", "no better", [ev], search_run=rid)
    return s, rid


def test_review_lists_the_runs_decisions_newest_first():
    s, rid = _reviewable()
    out = _call("search_review", {"run": rid})
    ds = out["decisions"]
    assert [(d["candidate"], d["verdict"]) for d in ds] == [("ma", "discard"), ("qaoa", "keep")]
    assert ds[0]["parent"] == "qaoa" and ds[0]["diff"] and ds[0]["rationale"] == "one angle per edge"
    assert ds[0]["suggested"]["verdict"] and ds[0]["evidence"] and ds[0]["reviewed"] is None
    assert out["to_review"] == 2


def test_accept_stamps_the_decision_and_the_count_drops():
    s, rid = _reviewable()
    d = _call("search_review", {"run": rid})["decisions"][1]
    out = _call("search_review", {"run": rid, "decision": d["id"], "action": "accept"})
    assert out["to_review"] == 1 and out["decision"]["reviewed"]["by"] == "mcp"  # the channel
    assert len(search.candidate(s, "p", "qaoa")["decisions"]) == 1
    assert _call("search_status", {"run": rid})["to_review"] == 1
    _err(_call("search_review", {"run": rid, "decision": d["id"], "action": "accept"}), "search_invalid")


def test_overturn_appends_a_human_decision_and_flips_the_status():
    s, rid = _reviewable()
    d = _call("search_review", {"run": rid})["decisions"][0]  # ma, discarded
    _err(_call("search_review", {"run": rid, "decision": d["id"], "action": "overturn"}), "search_invalid")
    out = _call("search_review", {"run": rid, "decision": d["id"], "action": "overturn", "reason": "keep it"})
    assert (out["decision"]["verdict"], out["decision"]["author"]) == ("keep", "human")
    assert search.candidate(s, "p", "ma")["status"] == "keep" and out["to_review"] == 1
    agents = {x["id"]: x for x in _call("search_review", {"run": rid})["decisions"]}[d["id"]]
    assert agents["reviewed"]["by"] == "mcp"  # the person's decision is human; the stamp names the channel


def test_a_review_through_the_chat_is_stamped_chat():
    """The user chose to stamp the channel a review came through (ide, mcp, chat)."""
    from qtless.ai.fake import FakeProvider, reply
    from qtless.chat import Chats

    s, rid = _reviewable()
    d = _call("search_review", {"run": rid})["decisions"][1]
    fake = FakeProvider([reply("", [("search_review", {"run": rid, "decision": d["id"], "action": "accept"})]),
                         reply("Accepted.")])
    list(Chats(provider=fake).new("p").send("accept it"))
    got = {x["id"]: x for x in _call("search_review", {"run": rid})["decisions"]}[d["id"]]
    assert got["reviewed"]["by"] == "chat"


def test_review_refuses_a_decision_of_another_run_or_a_bad_action():
    s, rid = _reviewable()
    other = _decided(s, project="q")  # no run
    _err(_call("search_review", {"run": rid, "decision": other["id"], "action": "accept"}), "search_invalid")
    _err(_call("search_review", {"run": rid, "decision": 999, "action": "accept"}), "search_invalid")
    d = _call("search_review", {"run": rid})["decisions"][0]
    _err(_call("search_review", {"run": rid, "decision": d["id"], "action": "maybe"}), "search_invalid")
    _err(_call("search_review", {"run": rid, "action": "accept"}), "search_invalid")


def test_project_summary_shows_runs_with_decisions_waiting():
    s, rid = _reviewable()
    assert _call("project_summary", {"name": "p"})["search_runs"] == [
        {"id": rid, "status": "running", "to_review": 2}]
    for d in _call("search_review", {"run": rid})["decisions"]:
        _call("search_review", {"run": rid, "decision": d["id"], "action": "accept"})
    assert _call("project_summary", {"name": "p"})["search_runs"] == []


# -- final review fixes -------------------------------------------------------------------------
def test_start_refuses_an_infinite_cap():
    _tiny()
    for cap in ("max_dollars", "max_hours"):
        for v in (float("inf"), "inf", float("nan")):
            _err(_call("search_start", {"project": "p", "suite": "tiny", cap: v}), "search_invalid")
    assert store.Store().search_runs() == []


def test_search_start_takes_an_effort_or_uses_the_configured_one():
    """The run's effort is an input; omitted, it is ai.toml's."""
    _tiny()
    out = _call("search_start", {"project": "e1", "suite": "tiny", "effort": "low"})
    assert out["effort"] == "low"
    assert _call("search_start", {"project": "e2", "suite": "tiny"})["effort"] == "medium"  # the built-in default
    err = _err(_call("search_start", {"project": "e3", "suite": "tiny", "effort": "extreme"}), "search_invalid")
    assert "low, medium, high, xhigh, max" in err


def test_the_round_prompt_says_when_to_finish_the_run():
    """The first real search run finished at $0.08 of $1.00 with a next step named in its own report."""
    from qtless.searchrun import SYSTEM

    assert "nothing promising is left in the setting" in SYSTEM
    assert "say why" in SYSTEM and "next step" in SYSTEM
    # the second real run finished in round 1 because the goal was met, naming a next step
    assert "Meeting the goal does not end the search" in SYSTEM and "a tenth of a cap" in SYSTEM


# -- edge cases
def test_caps_left_use_the_chat_spend_even_when_the_run_has_ended_without_spend():
    s = _tiny()
    rid = _call("search_start", {"project": "p", "suite": "tiny", "max_dollars": 1.0})["id"]
    s.claim_search_run(rid)
    s.add_spend(f"search-{rid}-1-abcd", 1, "anthropic", "claude-sonnet-5-5", {"input_tokens": 1}, 0.25)
    s.update_search_run(rid, status="failed", stop_reason="x", report="r")  # spend column left at 0
    assert _call("search_status", {"run": rid})["caps_left"]["dollars"] == pytest.approx(0.75)


def test_a_superseded_decision_is_not_overturned_and_not_counted():
    s = store.Store()
    s.create_project("p")
    rid = s.add_search_run("p", **_setting(s))
    first = _decided(s, run=rid)
    ev = first["evidence"]
    second = search.decide(s, "p", "qaoa", "discard", "changed my mind", ev, author="ai", search_run=rid)["decision"]
    assert s.to_review(rid) == 1
    with pytest.raises(search.SearchError, match="latest"):
        search.overturn(s, "p", first["id"], "no")
    assert len(search.candidate(s, "p", "qaoa")["decisions"]) == 2
    assert search.overturn(s, "p", second["id"], "yes")["decision"]["author"] == "human"


def test_start_says_when_it_created_the_project_and_survives_a_create_race(monkeypatch):
    _tiny()
    assert _call("search_start", {"project": "fresh", "suite": "tiny"})["project_created"] is True
    s = store.Store()
    s.update_search_run(s.search_runs()[0]["id"], status="stopped")
    again = _call("search_start", {"project": "fresh", "suite": "tiny"})
    assert again["project_created"] is False
    for r in s.search_runs():
        if r["status"] == "queued":
            s.update_search_run(r["id"], status="stopped")
    monkeypatch.setattr(store.Store, "projects", lambda self: [])  # the check misses a project another start just made
    assert _call("search_start", {"project": "fresh", "suite": "tiny"})["status"] == "queued"


def test_a_locked_database_during_a_review_is_a_busy_error(monkeypatch):
    import sqlite3

    s = _tiny()
    rid = _call("search_start", {"project": "p", "suite": "tiny"})["id"]
    s.claim_search_run(rid)
    d = _decided(s, run=rid)

    def locked(self, *a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(store.Store, "overturn_decision", locked)
    err = _err(_call("search_review", {"run": rid, "decision": d["id"], "action": "overturn", "reason": "no"}), "busy")
    assert "locked" in err and "try again" in err


def test_status_with_a_run_and_a_project_that_disagree_is_refused():
    _tiny()
    rid = _call("search_start", {"project": "p", "suite": "tiny"})["id"]
    _err(_call("search_status", {"run": rid, "project": "other"}), "search_invalid")
    assert _call("search_status", {"run": rid, "project": "p"})["id"] == rid


def test_a_missing_provider_key_is_refused_at_start(tmp_path, monkeypatch):
    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
              "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_IDENTITY_TOKEN", "QTLESS_AI_FAKE"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setattr(tools, "WORKER_HERE", True)  # qtless-server: the worker runs in this process
    _tiny()
    err = _err(_call("search_start", {"project": "p", "suite": "tiny"}), "no_key")
    assert "ANTHROPIC_API_KEY" in err and store.Store().search_runs() == []


def test_a_process_without_the_worker_does_not_check_the_key(tmp_path, monkeypatch):
    """qtless-mcp queues the run for qtless-server's worker, which holds the key; its own
    environment has none, so it must not refuse."""
    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
              "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_IDENTITY_TOKEN", "QTLESS_AI_FAKE"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setattr(tools, "WORKER_HERE", False)
    _tiny()
    assert _call("search_start", {"project": "p", "suite": "tiny"})["status"] == "queued"


def test_an_unverified_provider_is_refused_at_start_in_the_worker(monkeypatch):
    from qtless.ai import config, verified

    monkeypatch.setenv("QTLESS_AI_FAKE", "search")  # a scripted provider needs no key, but must be set up
    monkeypatch.setattr(tools, "WORKER_HERE", True)
    _tiny()
    err = _err(_call("search_start", {"project": "p", "suite": "tiny"}), "not_set_up")
    assert "Settings" in err and store.Store().search_runs() == []
    verified.record(config.load_config().model_for(None)[0], "claude-sonnet-5-5")
    assert _call("search_start", {"project": "p", "suite": "tiny"})["status"] == "queued"


def test_a_key_saved_in_settings_passes_the_start_check(tmp_path, monkeypatch):
    from qtless.ai import config, keys, verified

    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR",
              "ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_IDENTITY_TOKEN", "QTLESS_AI_FAKE"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setattr(tools, "WORKER_HERE", True)
    keys.set_key("anthropic", "sk-ant-stored-0123456789")
    verified.record(config.load_config().model_for(None)[0], "claude-sonnet-5-5")
    _tiny()
    assert _call("search_start", {"project": "p", "suite": "tiny"})["status"] == "queued"
