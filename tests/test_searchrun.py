"""The search runner.
A scripted provider replays tool calls; suites are built here and small, so nothing is spent."""
import time

import pytest

from qtless import search, store

SETTING = dict(goal="beat QAOA", suite="tiny", p=1, protocol_id="x", model="anthropic:claude-sonnet-5-5",
               effort="low", max_dollars=2.0, max_hours=2.0, max_rounds=10, stall_rounds=3)


TINY = {"suite": 1, "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 6]}, "held_out": 0.5}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


def _evaluated(s, recipe, split="dev") -> str:
    """The id of a complete evaluation of `recipe` on the tiny suite at p=1."""
    from qtless import evaluate, suites

    suites.create(s, TINY)
    return evaluate.evaluate(s, recipe, "tiny", 1, split)["id"]


# -- Task 1: store and search support ---------------------------------------------------------
def test_a_round_note_may_be_an_object(home):
    s = store.Store(home)
    s.create_project("p")
    rid = s.add_search_run("p", **SETTING)
    s.add_round_note(rid, {"round": 1, "note": "tried x", "keeps": 0})
    s.add_round_note(rid, "plain")
    assert s.search_run(rid)["notes"] == [{"round": 1, "note": "tried x", "keeps": 0}, "plain"]


def test_chat_spend_sums_one_prefix(home):
    s = store.Store(home)
    u = {"input_tokens": 1, "output_tokens": 1}
    s.add_spend("search-ab_1-1-x", 1, "fake", "m", u, 0.25)
    s.add_spend("search-ab_1-2-y", 1, "fake", "m", u, 0.5)
    s.add_spend("search-abX1-1-z", 1, "fake", "m", u, 4.0)  # `_` in the prefix is not a wildcard
    s.add_spend("other", 1, "fake", "m", u, 8.0)
    s.add_spend("search-ab_1-3-w", 1, "fake", "m", u, None)  # no known price
    assert s.chat_spend("search-ab_1-") == 0.75
    assert s.chat_spend("nothing-") == 0


def test_search_round_chats_are_left_out_of_the_chat_list(home):
    s = store.Store(home)
    s.create_project("p")
    s.create_chat("search-r1-1-aaaa", "p", "round 1", "m")
    s.create_chat("c1", "p", "mine", "m")
    assert [c["id"] for c in s.chats()] == ["c1"]
    assert s.chat("search-r1-1-aaaa")["title"] == "round 1"


def test_decide_tags_the_run(home):
    from qtless.recipe import QAOA

    s = store.Store(home)
    s.create_project("p")
    rid = s.add_search_run("p", **SETTING)
    search.add_candidate(s, "p", "qaoa", QAOA, rationale="baseline", search_run=rid)
    out = search.decide(s, "p", "qaoa", "discard", "the baseline", [_evaluated(s, QAOA)], search_run=rid)
    assert out["decision"]["search_run"] == rid


# -- Task 2: SearchTools ------------------------------------------------------------------------
def _run(s, project="p", **over) -> dict:
    from qtless import evaluate, suites

    suites.create(s, TINY)
    if project not in [p["name"] for p in s.projects()]:
        s.create_project(project)
    rid = s.add_search_run(project, **{**SETTING, "protocol_id": evaluate.protocol_id(None), **over})
    return s.search_run(rid)


def _call(t, tool, /, **args):
    import anyio

    from qtless import tools

    async def go():
        tok = tools.search_run.set(t.run["id"])
        try:
            return await t.call(tool, args)
        finally:
            tools.search_run.reset(tok)
    return anyio.run(go)


def test_only_the_search_tools_are_offered_and_others_refused(home):
    from qtless.searchrun import SearchTools

    t = SearchTools(_run(store.Store(home)), {})
    names = [x.name for x in t.specs()]
    assert names == ["recipe_help", "recipe_validate", "candidate_add", "evaluate", "leaderboard", "candidate_decide",
                     "project_note", "round_done", "search_finish"]
    assert all("author" not in x.parameters.get("properties", {}) for x in t.specs())
    r = _call(t, "run", circuit={"family": "ghz", "n": 2})
    assert not r.ok and r.error.startswith("[not_allowed] run is not a tool of a search run")


def test_the_run_project_is_filled_in_and_no_other_allowed(home):
    from qtless.recipe import QAOA
    from qtless.searchrun import SearchTools

    s = store.Store(home)
    s.create_project("other")
    t = SearchTools(_run(s), {})
    r = _call(t, "candidate_add", name="qaoa", recipe=QAOA, rationale="baseline")
    assert r.ok and r.data["search_run"] == t.run["id"] and r.data["author"] == "ai"
    r = _call(t, "candidate_add", project="other", name="x", recipe=QAOA, rationale="r")
    assert not r.ok and r.error.startswith("[not_allowed]") and "'p'" in r.error
    r = _call(t, "candidate_add", project="p", name="mine", recipe=QAOA, rationale="r", author="human")
    assert r.ok and r.data["author"] == "ai"


def test_evaluate_stays_in_the_run_setting(home):
    from qtless.recipe import QAOA
    from qtless.searchrun import SearchTools

    s = store.Store(home)
    t = SearchTools(_run(s), {})
    _call(t, "candidate_add", name="qaoa", recipe=QAOA, rationale="baseline")
    for args in ({"suite": "3reg-small", "p": 1}, {"suite": "tiny", "p": 2},
                 {"suite": "tiny", "p": 1, "protocol": {"restarts": 1}}):
        r = _call(t, "evaluate", candidate="qaoa", **args)
        assert not r.ok and r.error.startswith("[outside_setting]"), args
    r = _call(t, "evaluate", candidate="qaoa", suite="tiny", p=1, split="held_out")
    assert r.ok and r.data["evaluation"]["status"] == "complete"


def test_evaluate_is_refused_when_the_default_protocol_changed(home):
    from qtless.searchrun import SearchTools

    t = SearchTools(_run(store.Store(home), protocol_id="an-older-protocol"), {})
    r = _call(t, "evaluate", candidate="qaoa", suite="tiny", p=1)
    assert not r.ok and r.error.startswith("[outside_setting]") and "protocol" in r.error


def test_a_keep_is_counted_and_tagged(home):
    from qtless.recipe import QAOA
    from qtless.searchrun import SearchTools

    s = store.Store(home)
    state = {}
    t = SearchTools(_run(s), state)
    _call(t, "candidate_add", name="qaoa", recipe=QAOA, rationale="baseline")
    eid = _call(t, "evaluate", candidate="qaoa", suite="tiny", p=1).data["evaluation"]["id"]
    assert _call(t, "candidate_decide", candidate="qaoa", verdict="discard", reason="ref", evidence=[eid]).ok
    assert state.get("keeps", 0) == 0
    assert not _call(t, "candidate_decide", candidate="qaoa", verdict="keep", reason="r", evidence=[]).ok
    assert state.get("keeps", 0) == 0
    r = _call(t, "candidate_decide", candidate="qaoa", verdict="keep", reason="against it", evidence=[eid])
    assert r.ok and state["keeps"] == 1
    assert [d["search_run"] for d in s.candidates("p")[0]["decisions"]] == [t.run["id"]] * 2
    assert state["calls"] == 5


def test_round_done_and_search_finish_end_the_round(home):
    from qtless.searchrun import SearchTools

    s = store.Store(home)
    state = {}
    t = SearchTools(_run(s), state)
    assert _call(t, "round_done", note="tried two").ok and state["end"] == ("done", "tried two")
    assert _call(t, "recipe_help").ok  # the rest of the same message still runs; the loop then ends the round
    state.clear()
    assert _call(t, "search_finish", report="kept nothing").ok and state["end"] == ("finish", "kept nothing")
    assert not _call(t, "round_done", note="x").ok


# -- Task 3: Runner ------------------------------------------------------------------------------
def _claimed(s, **over) -> str:
    rid = _run(s, **over)["id"]
    assert s.claim_search_run(rid)["status"] == "running"
    return rid


def _runner(home, rid, replies=(), brain=None, **kw):
    from qtless.ai.config import Config
    from qtless.ai.fake import FakeProvider
    from qtless.searchrun import Runner

    fake = FakeProvider(replies, brain)
    return Runner(rid, home=home, provider=fake, cfg=kw.pop("cfg", Config()), poll=0.02, **kw), fake


def _done(note="n"):
    from qtless.ai.fake import reply

    return reply("", [("round_done", {"note": note})])


def _brain(report="final words", note="n"):
    """Every round ends at once with `note`; the report turn (no tools) answers `report`."""
    from qtless.ai.fake import reply

    return lambda system, messages: reply(report) if "final report" in system else _done(note)


def _first_texts(fake) -> list[str]:
    """The first user message of each conversation the runner opened."""
    return [r["messages"][0]["content"][0]["text"] for r in fake.requests if len(r["messages"]) == 1]


def test_round_two_starts_from_round_one_note_and_decisions(home):
    from qtless.ai.fake import reply
    from qtless.recipe import QAOA

    s = store.Store(home)
    rid = _claimed(s)

    def decide(system, messages):
        eid = next(b["content"] for m in messages for b in m["content"] if b.get("type") == "tool_result"
                   and '"evaluation"' in b["content"])
        import json
        eid = json.loads(eid)["evaluation"]["id"]
        return reply("Deciding.", [("candidate_decide", {"candidate": "qaoa", "verdict": "discard",
                                                         "reason": "it is the reference", "evidence": [eid]}),
                                   ("round_done", {"note": "evaluated the baseline"})])

    r, fake = _runner(home, rid, [
        reply("Adding the baseline.", [("candidate_add", {"name": "qaoa", "recipe": QAOA, "rationale": "baseline"}),
                                       ("evaluate", {"candidate": "qaoa", "suite": "tiny", "p": 1})]),
        decide,
        reply("", [("search_finish", {"report": "nothing beats it yet"})]),
    ])
    out = r.run()
    assert (out["status"], out["rounds"], out["report"]) == ("finished", 2, "nothing beats it yet")
    assert out["stop_reason"] == "the agent finished the run"
    assert [n["note"] for n in out["notes"]] == ["evaluated the baseline", "nothing beats it yet"]
    assert out["notes"][0]["keeps"] == 0 and out["notes"][0]["calls"] == 4 and out["notes"][0]["failed"] is None
    first, second = _first_texts(fake)
    assert "beat QAOA" in first and "tiny" in first
    assert "evaluated the baseline" in second and "qaoa: discard" in second and "it is the reference" in second
    assert "evaluated the baseline" not in first
    assert "Ranked table, dev:\n- qaoa: mean ratio " in second and "vs reference d = +0.0000" in second
    assert out["spend"] > 0 and out["spend"] == pytest.approx(s.chat_spend(f"search-{rid}-"))
    rounds = [c for c in s.conn.execute("SELECT id FROM chats WHERE id LIKE ?", (f"search-{rid}-%",)).fetchall()]
    assert len(rounds) == 2 and len(s.chat_messages(rounds[0][0])) == 5  # brief, call, results, call, results


def test_the_round_cap_stops_the_run_and_the_report_turn_writes_the_report(home):
    s = store.Store(home)
    rid = _claimed(s, max_rounds=2)
    out = _runner(home, rid, brain=_brain())[0].run()
    assert (out["status"], out["rounds"], out["stop_reason"]) == ("stopped", 2, "round cap: 2 rounds")
    assert out["report"] == "final words" and out["ended_at"]
    assert out["spend"] == pytest.approx(s.chat_spend(f"search-{rid}-"))  # the report turn counts
    assert len(s.conn.execute("SELECT 1 FROM chats WHERE id LIKE ?", (f"search-{rid}-report-%",)).fetchall()) == 1


def test_the_stall_rule_stops_the_run(home):
    s = store.Store(home)
    rid = _claimed(s, stall_rounds=2)
    out = _runner(home, rid, brain=_brain())[0].run()
    assert (out["status"], out["rounds"]) == ("stopped", 2)
    assert out["stop_reason"] == "stall: 2 rounds in a row without a new keep"


def test_two_failed_rounds_fail_the_run_with_a_plain_report(home):
    s = store.Store(home)
    rid = _claimed(s)
    down = [{"type": "error", "message": "[network] the API did not answer"}]
    out, fake = None, None
    r, fake = _runner(home, rid, [down, down], brain=_brain())
    out = r.run()
    assert (out["status"], out["rounds"]) == ("failed", 2)
    assert out["stop_reason"].startswith("two failed rounds in a row") and "[network]" in out["stop_reason"]
    assert [n["failed"] for n in out["notes"]] == ["[network] the API did not answer"] * 2
    assert len(fake.requests) == 2  # no report turn
    assert "Rounds: 2" in out["report"] and "[network]" in out["report"]


def test_a_refusal_fails_one_round_and_the_run_goes_on(home):
    from qtless.ai.fake import reply

    s = store.Store(home)
    rid = _claimed(s, max_rounds=2)
    out = _runner(home, rid, [reply("no", stop="refusal", category="cyber")], brain=_brain())[0].run()
    assert out["status"] == "stopped" and out["rounds"] == 2
    assert out["notes"][0]["failed"].startswith("[refused]") and out["notes"][1]["failed"] is None


def test_a_round_without_round_done_keeps_the_last_words_as_its_note(home):
    from qtless.ai.fake import reply

    s = store.Store(home)
    rid = _claimed(s, max_rounds=1)
    out = _runner(home, rid, [reply("I looked at the table and stopped.")], brain=_brain())[0].run()
    assert out["notes"][0]["note"] == "I looked at the table and stopped."


def test_a_model_without_a_price_is_refused(home, tmp_path):
    from qtless.ai.config import load_config

    toml = tmp_path / "ai.toml"
    toml.write_text('default = "anthropic:claude-new-9"\n[[provider]]\nname = "anthropic"\nkind = "anthropic"\n'
                    'models = ["claude-new-9"]\n')
    s = store.Store(home)
    rid = _claimed(s, model="anthropic:claude-new-9")
    r, fake = _runner(home, rid, brain=_brain(), cfg=load_config(toml))
    out = r.run()
    assert out["status"] == "failed" and out["stop_reason"].startswith("[price]") and not fake.requests
    assert out["report"]


def test_only_a_running_run_is_run(home):
    s = store.Store(home)
    rid = _run(s)["id"]
    with pytest.raises(ValueError, match="queued"):
        _runner(home, rid)[0].run()


# -- Task 4: stops inside a round, the watcher, resume ---------------------------------------------
DEAR = {"claude-sonnet-5-5": {"input": 10000, "output": 0}}  # $1 per scripted call (100 input tokens)


def _busy(system, messages):
    """Never ends a round by itself: one cheap tool call per model call."""
    from qtless.ai.fake import reply

    return reply("final words") if "final report" in system else reply("", [("recipe_help", {})])


def _report_chats(s, rid) -> int:
    return len(s.conn.execute("SELECT 1 FROM chats WHERE id LIKE ?", (f"search-{rid}-report-%",)).fetchall())


def test_the_dollar_cap_stops_inside_a_round_without_a_report_turn(home):
    from qtless.ai.config import Config

    s = store.Store(home)
    rid = _claimed(s, max_dollars=2.5)
    r, fake = _runner(home, rid, brain=_busy, cfg=Config(prices=DEAR))
    out = r.run()
    assert (out["status"], out["rounds"]) == ("stopped", 1) and out["stop_reason"].startswith("dollar cap: $3.00")
    assert len(fake.requests) == 3 and _report_chats(s, rid) == 0
    assert out["notes"][0]["note"].startswith("The round was stopped (dollar cap") and out["notes"][0]["failed"] is None
    assert out["spend"] == pytest.approx(3.0) and "Rounds: 1" in out["report"]


def test_the_time_cap_stops_inside_a_round(home):

    s = store.Store(home)
    rid = _claimed(s)
    later = [0.0]

    def brain(system, messages):
        later[0] = 3 * 3600
        return _busy(system, messages)

    r, fake = _runner(home, rid, brain=brain, clock=lambda: time.time() + later[0])
    out = r.run()
    assert (out["status"], out["rounds"], out["stop_reason"]) == ("stopped", 1, "time cap: 2 h")
    assert out["report"] == "final words" and _report_chats(s, rid) == 1


def test_a_stop_request_stops_inside_a_round(home):
    s = store.Store(home)
    rid = _claimed(s)

    def brain(system, messages):
        if "final report" not in system:
            store.Store(home).update_search_run(rid, stop_requested=True)
        return _busy(system, messages)

    out = _runner(home, rid, brain=brain)[0].run()
    assert (out["status"], out["rounds"], out["stop_reason"]) == ("stopped", 1, "stop requested")
    assert out["report"] == "final words"


def test_the_daily_cap_stops_the_run(home):
    from qtless.ai.config import Config

    s = store.Store(home)
    rid = _claimed(s)
    r, fake = _runner(home, rid, brain=_busy, cfg=Config(prices=DEAR, daily=0.5))
    out = r.run()
    assert out["status"] == "stopped" and out["stop_reason"].startswith("[budget] daily cap of $0.50 reached")
    assert len(fake.requests) == 1 and _report_chats(s, rid) == 0


def _evaluating_run(home, rid, before):
    """A round that adds the baseline, then evaluates it; `before()` runs as the evaluate call is made."""
    from qtless.ai.fake import reply
    from qtless.recipe import QAOA

    def evaluate_call(system, messages):
        before()
        return reply("", [("evaluate", {"candidate": "qaoa", "suite": "tiny", "p": 1})])

    return _runner(home, rid, [
        reply("", [("candidate_add", {"name": "qaoa", "recipe": QAOA, "rationale": "baseline"})]),
        evaluate_call], brain=_brain())


def _round_one_result(s, rid) -> dict:
    [(chat,)] = s.conn.execute("SELECT id FROM chats WHERE id LIKE ?", (f"search-{rid}-1-%",)).fetchall()
    return s.chat_messages(chat)[-1]["content"][0]


def test_a_stop_asked_before_an_evaluation_starts_cancels_it(home, monkeypatch):
    from qtless import evaluate

    real = evaluate._instance

    def slow(*a, **kw):  # a warm tiny evaluation can end inside the watcher's poll; keep it running until it cancels
        time.sleep(0.5)
        return real(*a, **kw)

    monkeypatch.setattr(evaluate, "_instance", slow)
    s = store.Store(home)
    rid = _claimed(s)
    r, _ = _evaluating_run(home, rid, lambda: store.Store(home).update_search_run(rid, stop_requested=True))
    out = r.run()
    assert out["stop_reason"] == "stop requested"
    result = _round_one_result(s, rid)
    assert result["is_error"] and result["content"].startswith("[cancelled]")
    assert s.conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0] == 0  # nothing finished


def test_a_stop_during_an_evaluation_stores_it_stopped_and_it_resumes_later(home, monkeypatch):
    import anyio

    from qtless import evaluate, tools

    s = store.Store(home)
    rid = _claimed(s)
    real = evaluate._instance

    def first_then_stop(*a, **kw):  # the stop arrives after the first instance is done
        out = real(*a, **kw)
        if not store.Store(home).search_run(rid)["stop_requested"]:
            store.Store(home).update_search_run(rid, stop_requested=True)
            time.sleep(0.5)  # the watcher cancels before the next instance starts
        return out

    monkeypatch.setattr(evaluate, "_instance", first_then_stop)
    out = _evaluating_run(home, rid, lambda: None)[0].run()
    assert out["stop_reason"] == "stop requested"
    assert _round_one_result(s, rid)["content"].startswith("[cancelled]")
    rows = s.conn.execute("SELECT status, results FROM evaluations").fetchall()
    assert [r[0] for r in rows] == ["stopped"] and len(__import__("json").loads(rows[0][1])) == 1
    monkeypatch.setattr(evaluate, "_instance", real)
    again = anyio.run(tools.registry.call, "evaluate", {"project": "p", "candidate": "qaoa", "suite": "tiny", "p": 1})
    assert again.ok and again.data["evaluation"]["status"] == "complete"


class Died(BaseException):
    """The process going away in the middle of a round."""


def test_a_restart_resumes_a_running_run_at_its_next_round(home):
    from qtless.ai.fake import reply

    s = store.Store(home)
    rid = _claimed(s)

    def die(system, messages):
        raise Died()

    r, _ = _runner(home, rid, [_done("first round"), reply("", [("recipe_help", {})]), die])
    with pytest.raises(BaseException) as e:
        r.run()
    assert isinstance(e.value, Died) or "Died" in repr(e.value)
    left = s.search_run(rid)
    assert (left["status"], left["rounds"]) == ("running", 1)
    spent = s.chat_spend(f"search-{rid}-")
    r2, fake2 = _runner(home, rid, [reply("", [("search_finish", {"report": "done"})])])
    out = r2.run()
    assert (out["status"], out["rounds"]) == ("finished", 2) and [n["round"] for n in out["notes"]] == [1, 2]
    assert "first round" in _first_texts(fake2)[0]
    assert out["spend"] == pytest.approx(s.chat_spend(f"search-{rid}-")) and out["spend"] > spent > 0


# -- final review fixes -------------------------------------------------------------------------
def test_calls_after_round_done_in_the_same_message_still_run(home):
    from qtless.ai.fake import reply
    from qtless.recipe import QAOA

    s = store.Store(home)
    rid = _claimed(s, max_rounds=1)
    out = _runner(home, rid, [reply("", [("round_done", {"note": "added the baseline"}),
                                         ("candidate_add", {"name": "qaoa", "recipe": QAOA, "rationale": "b"})])],
                  brain=_brain())[0].run()
    assert [c["name"] for c in s.candidates("p")] == ["qaoa"]
    assert out["notes"][0]["note"] == "added the baseline" and out["notes"][0]["calls"] == 2


def test_the_brief_shows_each_candidate_recipe_and_rationale(home):
    import json

    from qtless.ai.fake import reply
    from qtless.recipe import QAOA

    s = store.Store(home)
    rid = _claimed(s, max_rounds=2)
    r, fake = _runner(home, rid, [
        reply("", [("candidate_add", {"name": "qaoa", "recipe": QAOA, "rationale": "the reference shape"}),
                   ("round_done", {"note": "n"})])], brain=_brain())
    r.run()
    second = _first_texts(fake)[1]
    canon = s.candidates("p")[0]["canonical"]
    assert "the reference shape" in second and json.dumps(canon, separators=(",", ":")) in second


def test_the_report_turn_is_short_and_calls_fit_the_dollars_left(home):
    from qtless.ai.config import Config

    s = store.Store(home)
    rid = _claimed(s, max_rounds=1, max_dollars=2.0)
    r, fake = _runner(home, rid, brain=_brain(), cfg=Config(prices={"claude-sonnet-5-5": {"input": 0, "output": 100}}))
    r.run()
    assert fake.requests[0]["settings"].max_tokens == 20000  # $2 left at $100 per million output tokens
    assert fake.requests[-1]["settings"].max_tokens == 4000  # the report turn


def test_a_resume_after_the_last_note_ends_the_run_without_a_new_round(home):
    s = store.Store(home)
    rid = _claimed(s, max_rounds=1)
    s.add_round_note(rid, {"round": 1, "note": "n", "keeps": 0, "calls": 1, "usd": 0, "failed": None, "finish": None})
    s.update_search_run(rid, rounds=1)  # the process died before the run was ended
    r, fake = _runner(home, rid, brain=_brain())
    out = r.run()
    assert (out["status"], out["stop_reason"], out["rounds"]) == ("stopped", "round cap: 1 rounds", 1)
    assert len(fake.requests) == 1 and "final report" in fake.requests[0]["system"]


def test_a_resume_after_a_finish_note_finishes_the_run(home):
    s = store.Store(home)
    rid = _claimed(s)
    s.add_round_note(rid, {"round": 1, "note": "all done", "keeps": 0, "calls": 1, "usd": 0, "failed": None,
                           "finish": "all done"})
    s.update_search_run(rid, rounds=1)
    r, fake = _runner(home, rid, brain=_brain())
    out = r.run()
    assert (out["status"], out["report"]) == ("finished", "all done") and not fake.requests


def test_a_note_written_before_rounds_was_updated_is_not_redone(home):
    s = store.Store(home)
    rid = _claimed(s, max_rounds=2)
    s.add_round_note(rid, {"round": 1, "note": "n", "keeps": 0, "calls": 1, "usd": 0, "failed": None, "finish": None})
    out = _runner(home, rid, brain=_brain())[0].run()  # rounds is still 0
    assert [n["round"] for n in out["notes"]] == [1, 2] and out["rounds"] == 2


def test_one_message_cannot_make_more_than_40_tool_calls(home):
    from qtless.ai.fake import reply

    s = store.Store(home)
    rid = _claimed(s, max_rounds=1)
    _runner(home, rid, [reply("", [("recipe_validate", {"recipe": {"bad": 1}})] * 45)], brain=_brain())[0].run()
    [(chat,)] = s.conn.execute("SELECT id FROM chats WHERE id LIKE ?", (f"search-{rid}-1-%",)).fetchall()
    results = s.chat_messages(chat)[2]["content"]
    assert len(results) == 45 and sum(r["content"].startswith("[limit]") for r in results) == 5


def test_the_system_prompt_leaves_the_goal_to_the_brief(home):
    s = store.Store(home)
    rid = _claimed(s, max_rounds=1, goal="find a recipe with fewer two-qubit gates")
    r, fake = _runner(home, rid, brain=_brain())
    r.run()
    assert "beat the reference QAOA" not in fake.requests[0]["system"]
    assert "find a recipe with fewer two-qubit gates" in _first_texts(fake)[0]


BAD = [{"type": "error", "message": "[bad_output] the model's tool input was not valid JSON "
                                    "(expected value at line 1 column 9)\nNext: send again"}]


def test_a_tool_input_that_does_not_parse_is_sent_again_and_the_round_goes_on(home):
    s = store.Store(home)
    rid = _claimed(s, max_rounds=1)
    out = _runner(home, rid, [BAD], brain=_brain(note="went on"))[0].run()
    assert out["notes"][0]["failed"] is None and out["notes"][0]["note"] == "went on"


def test_a_tool_input_that_twice_does_not_parse_fails_the_round_with_the_parser_text(home):
    s = store.Store(home)
    rid = _claimed(s, max_rounds=1)
    out = _runner(home, rid, [BAD, BAD], brain=_brain())[0].run()
    assert out["notes"][0]["failed"].startswith("[bad_output]") and "column 9" in out["notes"][0]["failed"]


def test_a_fake_mode_other_than_search_warns(home, monkeypatch, caplog):
    from qtless.searchrun import Runner

    monkeypatch.setenv("QTLESS_AI_FAKE", "echo")
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(home / "ai.toml"))
    s = store.Store(home)
    s.create_project("p")
    rid = s.add_search_run("p", **SETTING)
    with caplog.at_level("WARNING"):
        try:
            Runner(rid, home=home)._setup(s.search_run(rid))
        except Exception:  # noqa: BLE001
            pass
    assert any("QTLESS_AI_FAKE" in r.getMessage() and "echo" in r.getMessage() for r in caplog.records)


def _tool_msg(content, error=False):
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": content,
                                         "is_error": error}]}


@pytest.mark.parametrize("bad", ["not json", [1, 2], None])
def test_the_scripted_brain_ends_the_round_when_an_evaluation_failed(bad):
    import anyio

    from qtless.ai.fake import scripted

    brief = {"role": "user", "content": [{"type": "text", "text":
             "suite 'tiny', p = 1\nThis is round 1 of at most 3."}]}
    msgs = [brief, _tool_msg("[]"), _tool_msg("[]"), _tool_msg(bad, error=True)]

    async def go():
        return [ev async for ev in scripted("search").stream("", msgs, [], None)]
    evs = anyio.run(go)
    assert any(b.get("name") == "round_done" for e in evs for b in e.get("content", [])
               if isinstance(b, dict)), evs


# -- edge cases
def test_a_cap_lowered_in_settings_mid_run_is_seen(home, tmp_path, monkeypatch):
    toml = tmp_path / "ai.toml"
    toml.write_text('[prices]\n"claude-sonnet-5-5" = {input = 1, output = 1}\n')
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(toml))
    s = store.Store(home)
    rid = _claimed(s)
    r, _ = _runner(home, rid, brain=_done, cfg=None)
    r._setup(s.search_run(rid))
    s.add_spend("other", 1, "fake", "m", {"input_tokens": 1, "output_tokens": 1}, 8.0)
    assert r._stop_reason(s, s.search_run(rid)) is None
    toml.write_text('[budget]\ndaily = 1.0\n[prices]\n"claude-sonnet-5-5" = {input = 1, output = 1}\n')
    got = r._stop_reason(s, s.search_run(rid))
    assert got and got[1] == "budget" and "daily cap" in got[0]


def test_a_cancelled_evaluation_does_not_ask_for_a_person(home):
    s = store.Store(home)
    rid = _claimed(s)
    r, _ = _evaluating_run(home, rid, lambda: store.Store(home).update_search_run(rid, stop_requested=True))
    r.run()
    content = _round_one_result(s, rid)["content"]
    assert content.startswith("[cancelled]") and "person" not in content


def test_evaluate_fills_the_runs_suite_and_p(home):
    from qtless.recipe import QAOA
    from qtless.searchrun import SearchTools

    s = store.Store(home)
    t = SearchTools(_run(s), {})
    _call(t, "candidate_add", name="qaoa", recipe=QAOA, rationale="baseline")
    r = _call(t, "evaluate", candidate="qaoa")
    assert r.ok and r.data["evaluation"]["status"] == "complete"
    r = _call(t, "evaluate", candidate="qaoa", suite="3reg-small")
    assert not r.ok and r.error.startswith("[outside_setting]")
