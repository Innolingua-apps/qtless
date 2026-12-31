"""The search run worker in qtless-server and the one GPU lock it shares with the chat and the IDE's runs."""
import sys
import threading
import time

import anyio
import pytest


# -- Task 1: one GPU lock ---------------------------------------------------------------------
def test_the_gpu_lock_is_shared_across_event_loops():
    from qtless import jobs, tools

    order = []

    async def take():
        async with tools.jobs_async._gpu_lock():
            order.append("loop")

    assert jobs.GPU.acquire(timeout=1)
    t = threading.Thread(target=anyio.run, args=(take,))
    t.start()
    time.sleep(0.2)
    order.append("thread")
    jobs.GPU.release()
    t.join(5)
    assert order == ["thread", "loop"]


def test_a_cancelled_wait_for_the_gpu_lock_does_not_hold_it():
    from qtless import jobs, tools

    async def wait_then_give_up():
        with anyio.move_on_after(0.2):
            async with tools.jobs_async._gpu_lock():
                pytest.fail("got a held lock")

    assert jobs.GPU.acquire(timeout=1)
    try:
        anyio.run(wait_then_give_up)
    finally:
        jobs.GPU.release()
    assert jobs.GPU.acquire(timeout=1)
    jobs.GPU.release()


def test_the_ide_runs_use_the_same_lock():
    from qtless import jobs
    from qtless.web_routes import sim

    assert sim._compute_lock is jobs.GPU


# -- Task 2: the worker -----------------------------------------------------------------------
from test_searchrun import (  # noqa: E402,F401 - shared fixtures
    Died,
    _brain,
    _claimed,
    _done,
    _evaluating_run,
    _run,
    _runner,
    home,
)

from qtless import store  # noqa: E402

if sys.version_info < (3, 11):
    from exceptiongroup import BaseExceptionGroup  # noqa: E402 - anyio's backport of the 3.11 builtin


def _worker(home, fakes, **kw):
    """A worker whose runners use the scripted providers in `fakes`, keyed by run id
    (`None`: the default script, every round ends at once and the report turn answers)."""
    from qtless.searchrun import Worker

    def runner(run_id):
        replies, brain = fakes.get(run_id, fakes.get(None, ((), _brain())))
        return _runner(home, run_id, replies, brain)[0]

    return Worker(home=home, runner=runner, poll=0.02, **kw)


def test_a_queued_run_is_picked_up_and_run_to_its_end(home):
    s = store.Store(home)
    rid = _run(s, max_rounds=1)["id"]
    w = _worker(home, {})
    assert w.step() == rid
    out = s.search_run(rid)
    assert (out["status"], out["rounds"], out["report"]) == ("stopped", 1, "final words")
    assert w.step() is None


def test_a_running_run_is_resumed_before_a_queued_one_is_claimed(home):
    s = store.Store(home)
    queued = _run(s, project="a", max_rounds=1)["id"]
    left = _run(s, project="b", max_rounds=1)["id"]
    s.claim_search_run(left)
    w = _worker(home, {})
    assert [w.step(), w.step(), w.step()] == [left, queued, None]
    assert {s.search_run(r)["status"] for r in (queued, left)} == {"stopped"}


def test_after_a_restart_the_worker_resumes_at_the_next_round_with_nothing_done_twice(home):
    from qtless.ai.fake import reply
    from qtless.recipe import QAOA

    def die(system, messages):
        raise Died()

    s = store.Store(home)
    rid = _run(s, max_rounds=2)["id"]
    first = [reply("", [("candidate_add", {"name": "qaoa", "recipe": QAOA, "rationale": "b"}),
                        ("round_done", {"note": "added the baseline"})]), die]
    with pytest.raises(BaseException) as e:
        _worker(home, {rid: (first, None)}).step()
    leaves = e.value.exceptions if isinstance(e.value, BaseExceptionGroup) else [e.value]  # anyio wraps it
    assert leaves and all(isinstance(x, Died) for x in leaves), repr(e.value)  # and nothing else escaped
    assert (s.search_run(rid)["status"], s.search_run(rid)["rounds"]) == ("running", 1)

    seen = []

    def runner(run_id):
        r, fake = _runner(home, run_id, brain=_brain())
        seen.append(fake)
        return r

    from qtless.searchrun import Worker

    assert Worker(home=home, runner=runner).step() == rid  # the process started again
    out = s.search_run(rid)
    assert (out["status"], [n["round"] for n in out["notes"]]) == ("stopped", [1, 2])
    assert [c["name"] for c in s.candidates("p")] == ["qaoa"]
    asked = [r["messages"][0]["content"][0]["text"] for r in seen[0].requests if len(r["messages"]) == 1]
    assert "added the baseline" in asked[0] and "round 2" in asked[0].lower()


def test_a_runner_error_fails_its_run_and_the_worker_goes_on(home):
    s = store.Store(home)
    bad = _run(s, project="a", max_rounds=1)["id"]
    good = _run(s, project="b", max_rounds=1)["id"]
    from qtless.searchrun import Worker

    def runner(run_id):
        r = _runner(home, run_id, brain=_brain())[0]
        if run_id == bad:
            def boom():
                raise RuntimeError("disk on fire")
            r.run = boom
        return r

    w = Worker(home=home, runner=runner)
    assert w.step() == bad
    out = s.search_run(bad)
    assert out["status"] == "failed" and out["stop_reason"].startswith("[internal_error]")
    assert "disk on fire" in out["stop_reason"] and out["report"].startswith("The run ended")
    assert w.step() == good and s.search_run(good)["status"] == "stopped"


def test_serve_picks_up_a_run_queued_later_and_returns_once_stopped(home):
    s = store.Store(home)
    s.create_project("p")
    w = _worker(home, {})
    stop = threading.Event()
    t = threading.Thread(target=w.serve, args=(stop,))
    t.start()
    try:
        time.sleep(0.1)
        rid = _run(s, max_rounds=1)["id"]
        deadline = time.time() + 30
        while s.search_run(rid)["status"] != "stopped" and time.time() < deadline:
            time.sleep(0.05)
        assert s.search_run(rid)["status"] == "stopped"
    finally:
        stop.set()
        t.join(5)
    assert not t.is_alive()


def test_the_server_starts_the_worker_thread(home, monkeypatch):
    from qtless import searchrun, server, tools

    served = threading.Event()
    monkeypatch.setattr(searchrun.Worker, "serve", lambda self, stop: served.set())
    monkeypatch.setattr(tools, "WORKER_HERE", False)
    t = server._start_worker()
    t.join(5)
    assert served.is_set() and t.daemon and t.name == "search-worker"
    assert tools.WORKER_HERE  # search_start checks the provider key in this process


# -- final review fixes -------------------------------------------------------------------------
def test_an_ide_run_waiting_for_the_gpu_stops_when_cancelled(home):
    from qtless import jobs, server
    from qtless.web_routes import sim

    out = []

    def call():
        try:
            out.append(sim._as_job({"job": "j-wait"}, lambda: "ran"))
        except server.ApiError as e:
            out.append(e)

    assert jobs.GPU.acquire(timeout=1)  # a search run's evaluation holds the GPU
    try:
        t = threading.Thread(target=call)
        t.start()
        deadline = time.time() + 5
        while "j-wait" not in sim._jobs and time.time() < deadline:
            time.sleep(0.01)
        sim._jobs["j-wait"].cancel()
        t.join(2)
        assert not t.is_alive(), "the cancelled run still waits for the GPU"
    finally:
        jobs.GPU.release()
        t.join(5)
    assert isinstance(out[0], server.ApiError) and out[0].status == 409


def test_a_run_ends_failed_even_when_its_report_cannot_be_built(home):
    from qtless.searchrun import Worker

    s = store.Store(home)
    bad = _run(s, project="a", max_rounds=1)["id"]
    good = _run(s, project="b", max_rounds=1)["id"]

    def runner(run_id):
        r = _runner(home, run_id, brain=_brain())[0]
        if run_id == bad:
            def boom(*a, **k):
                raise RuntimeError("disk on fire")
            r.run = boom
            r._plain_report = boom
        return r

    w = Worker(home=home, runner=runner)
    assert w.step() == bad
    out = s.search_run(bad)
    assert out["status"] == "failed" and "disk on fire" in out["stop_reason"] and out["report"]
    assert w.step() == good


def _set_up():
    """Every provider of ai.toml passed Test (what AI → Settings records)."""
    from qtless.ai import verified
    from qtless.ai.config import load_config

    for p in load_config().providers:
        verified.record(p, p.models[0])


def test_the_worker_stops_a_run_on_a_provider_not_set_up(home, monkeypatch):
    """qtless-mcp queues a run without the Test check (it has no key to fingerprint); the
    worker, which has, ends it before any round or spend."""
    from qtless.searchrun import Worker

    monkeypatch.setenv("QTLESS_AI_FAKE", "search")
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(home / "ai.toml"))
    s = store.Store(home)
    rid = _run(s, max_rounds=2)["id"]
    assert Worker(home=home, poll=0.02).step() == rid
    out = s.search_run(rid)
    assert out["status"] == "failed" and out["stop_reason"].startswith("[not_set_up]") and out["rounds"] == 0
    assert "AI → Settings" in out["stop_reason"] and s.spend() == []


def test_the_scripted_search_brain_runs_a_whole_run(home, monkeypatch):
    """QTLESS_AI_FAKE=search: the worker's own runner plays a run without spending, for the
    browser check: round 1 adds, evaluates and decides two candidates, round 2 ends at once."""
    from qtless import search
    from qtless.searchrun import Worker

    monkeypatch.setenv("QTLESS_AI_FAKE", "search")
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(home / "ai.toml"))
    _set_up()
    s = store.Store(home)
    rid = _run(s, max_rounds=2)["id"]
    assert Worker(home=home, poll=0.02).step() == rid
    out = s.search_run(rid)
    assert (out["status"], out["rounds"], out["stop_reason"]) == ("stopped", 2, "round cap: 2 rounds")
    assert out["report"].startswith("The scripted search")
    assert {c["name"]: c["status"] for c in search.candidates(s, "p")} == {"qaoa": "discard", "ma": "keep"}
    assert s.to_review(rid) == 2
    assert [n["failed"] for n in out["notes"]] == [None, None]


# -- edge cases
def test_serve_survives_a_store_error_between_runs(home):
    import sqlite3

    w = _worker(home, {}, **{})
    calls = []

    def step():
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return None
    w.step = step
    stop = threading.Event()
    t = threading.Thread(target=w.serve, args=(stop,))
    t.start()
    deadline = time.time() + 10
    while len(calls) < 3 and time.time() < deadline:
        time.sleep(0.02)
    stop.set()
    t.join(5)
    assert len(calls) >= 3 and not t.is_alive()


def test_a_runner_that_returns_with_the_run_still_running_fails_it(home):
    s = store.Store(home)
    rid = _run(s)["id"]

    class Lazy:
        def run(self):
            return None

        def fail(self, reason):
            store.Store(home).update_search_run(rid, status="failed", stop_reason=reason, report="r")

    from qtless.searchrun import Worker

    assert Worker(home=home, runner=lambda run_id: Lazy(), poll=0.02).step() == rid
    got = s.search_run(rid)
    assert got["status"] == "failed" and "still running" in got["stop_reason"]


def test_an_idle_worker_does_not_create_the_home(tmp_path):
    from qtless.searchrun import Worker

    home = tmp_path / "never"
    assert Worker(home=home, poll=0.02).step() is None
    assert not home.exists()


def test_a_waiter_gets_the_gpu_lock_as_soon_as_it_is_freed():
    from qtless import jobs, tools

    async def take():
        async with tools.jobs_async._gpu_lock():
            return time.perf_counter()

    worst = 0.0
    for _ in range(15):
        assert jobs.GPU.acquire(timeout=1)
        res = []
        t = threading.Thread(target=lambda: res.append(anyio.run(take)))
        t.start()
        time.sleep(0.15)
        freed = time.perf_counter()
        jobs.GPU.release()
        t.join(5)
        worst = max(worst, res[0] - freed)
    assert worst < 0.4, worst  # generous: load must not fail it; polling at 1 s would still miss


def test_a_stop_cancels_an_evaluation_that_is_still_waiting_for_the_gpu(home):
    from qtless import jobs

    s = store.Store(home)
    rid = _claimed(s)
    r, _ = _evaluating_run(home, rid, lambda: store.Store(home).update_search_run(rid, stop_requested=True))
    out = []
    assert jobs.GPU.acquire(timeout=5)
    t = threading.Thread(target=lambda: out.append(r.run()))
    t.start()
    try:
        t.join(20)
        ended = not t.is_alive()
    finally:
        jobs.GPU.release()  # never leave it held, whatever happened
    t.join(120)
    assert ended, "the run kept waiting for the GPU after a stop"
    assert out[0]["stop_reason"] == "stop requested"
