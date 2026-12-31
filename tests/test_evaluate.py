"""Evaluation: a recipe scored on a suite."""
import pytest

import qtless
from qtless import evaluate as ev
from qtless import jobs, store, suites
from qtless.recipe import QAOA

SPEC = {"suite": 1, "name": "t", "graphs": {"kind": "random_regular", "degree": 3, "n": [6, 8], "per_n": 2, "seed": 3},
        "held_out": 0.5}
FAST = {"protocol": 1, "restarts": 1, "seed": 0, "max_iter": 40}
PLUS = {"recipe": 1, "name": "plus", "layer": [{"gate": "h", "on": "nodes"}]}  # no parameters: cut = W / 2


@pytest.fixture
def s(tmp_path):
    st = store.Store(tmp_path)
    suites.create(st, SPEC)
    yield st
    st.close()


def test_protocol_defaults_and_id():
    assert ev.validate_protocol(None) == {"protocol": 2, "restarts": 8, "seed": 0, "max_iter": 200,
                                          "start": "uniform(0, pi)"}
    assert ev.validate_protocol({"protocol": 2, "restarts": 8}) == ev.validate_protocol(None)
    assert ev.protocol_id(None) == ev.protocol_id({"seed": 0, "protocol": 2}) != ev.protocol_id(FAST)
    assert len(ev.protocol_id(None)) == 64


def test_protocol_1_keeps_its_id():
    # evaluations stored before protocol 2 stay reachable as {"protocol": 1}
    import hashlib
    import json
    old = {"protocol": 1, "restarts": 8, "seed": 0, "max_iter": 200, "start": "uniform(0, pi)"}
    want = hashlib.sha256(json.dumps(old, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert ev.protocol_id({"protocol": 1}) == want != ev.protocol_id(None)


def test_protocol_2_optimises_in_single_precision_and_reports_exact_values(s):
    import numpy as np

    from qtless.api import simulate

    one = ev.evaluate(s, QAOA, "t", 2, protocol=FAST)
    two = ev.evaluate(s, QAOA, "t", 2, protocol={**FAST, "protocol": 2})
    assert one["protocol_id"] != two["protocol_id"]
    for a, b in zip(one["results"], two["results"]):
        assert b["ratio"] == pytest.approx(a["ratio"], abs=1e-3)
        x = s.suite("t")["instances"][b["idx"]]
        from qtless.recipe import build
        circ = build(QAOA, {"n": x["n"], "edges": x["edges"], "weights": x["weights"]}, 2)
        exact = simulate(circ, ev._cost(x["edges"], x["weights"]), params=b["params"],
                         dtype=np.complex128).expectation
        assert b["value"] == pytest.approx(float(np.real(exact)), abs=1e-10)


@pytest.mark.parametrize("protocol, path", [
    ({"protocol": 3}, "protocol.protocol"), ({"protocol": True}, "protocol.protocol"),
    ({"protocol": 1, "restarts": -1}, "protocol.restarts"),
    ({"protocol": 1, "max_iter": 0}, "protocol.max_iter"), ({"protocol": 1, "start": "zero"}, "protocol.start"),
    ({"protocol": 1, "tol": 1}, "protocol.tol"), ("fast", "protocol"),
])
def test_protocol_errors(protocol, path):
    with pytest.raises(ev.EvaluationError) as ei:
        ev.validate_protocol(protocol)
    assert ei.value.path == path and ei.value.hint


def test_a_score_reads_as_at_least(s):
    e = ev.evaluate(s, QAOA, "t", 1, protocol=FAST)
    assert e["status"] == "complete" and e["split"] == "dev" and not e["cached"]
    inst = {x["idx"]: x for x in s.suite("t")["instances"]}
    assert [r["idx"] for r in e["results"]] == [x for x in inst if inst[x]["split"] == "dev"]
    for r in e["results"]:
        x = inst[r["idx"]]
        assert r["cut"] == pytest.approx((sum(x["weights"]) - r["value"]) / 2)
        assert r["ratio"] == pytest.approx(r["cut"] / x["optimum"]) and 0.6 < r["ratio"] <= 1 + 1e-9
        assert set(r["params"]) == {"gamma1", "beta1"} and r["calls"] > 0
    sm = e["summary"]
    assert sm["mean_ratio"] == pytest.approx(sum(r["ratio"] for r in e["results"]) / 2)
    assert sm["worst_ratio"] == min(r["ratio"] for r in e["results"]) and set(sm["by_n"]) == {"6", "8"}
    assert sm["params"] == 2 and sm["two_qubit_gates"] == pytest.approx(10.5) and sm["calls"] > 0
    assert "at least" in sm["exactness"]


def test_a_recipe_without_parameters_is_just_run(s):
    e = ev.evaluate(s, PLUS, "t", 1, protocol=FAST)
    for r in e["results"]:
        x = s.suite("t")["instances"][r["idx"]]
        assert r["value"] == pytest.approx(0, abs=1e-9) and r["cut"] == pytest.approx(sum(x["weights"]) / 2)
        assert r["params"] == {} and r["calls"] == 1


def test_evaluation_is_deterministic(tmp_path):
    out = []
    for k in range(2):
        st = store.Store(tmp_path / str(k))
        suites.create(st, SPEC)
        out.append(ev.evaluate(st, QAOA, "t", 2, protocol=FAST)["results"])
        st.close()
    strip = [[{k: v for k, v in r.items() if k != "seconds"} for r in rs] for rs in out]
    assert strip[0] == strip[1]


def test_the_same_key_is_served_from_the_store(s, monkeypatch):
    a = ev.evaluate(s, QAOA, "t", 1, protocol=FAST)
    monkeypatch.setattr(ev, "minimize", lambda *a, **k: pytest.fail("recomputed"))
    b = ev.evaluate(s, {**QAOA, "name": "renamed"}, "t", 1, protocol=FAST)
    assert b["cached"] and b["id"] == a["id"] and b["results"] == a["results"]


def test_a_new_qtless_version_recomputes_and_keeps_both(s, monkeypatch):
    a = ev.evaluate(s, QAOA, "t", 1, protocol=FAST)
    monkeypatch.setattr(qtless, "__version__", "9.9.9")
    b = ev.evaluate(s, QAOA, "t", 1, protocol=FAST)
    assert not b["cached"] and b["id"] != a["id"] and b["version"] == "9.9.9"
    assert s.evaluation(a["id"])["version"] == a["version"] != "9.9.9"


def test_a_stopped_evaluation_resumes(s, monkeypatch):
    calls = []
    real = ev.minimize
    monkeypatch.setattr(ev, "minimize", lambda *a, **k: calls.append(1) or real(*a, **k))
    job = jobs.Job()
    seen = []

    def progress(done, total):
        seen.append((done, total))
        if done == 1:
            job.cancel()

    with pytest.raises(jobs.Cancelled):
        job.run(lambda: ev.evaluate(s, QAOA, "t", 1, split="held_out", protocol=FAST, progress=progress))
    stopped = s.latest_evaluation(**ev.key(s, QAOA, "t", 1, "held_out", FAST))
    assert stopped["status"] == "stopped" and len(stopped["results"]) == 1 and len(calls) == 1
    e = ev.evaluate(s, QAOA, "t", 1, split="held_out", protocol=FAST)
    assert e["status"] == "complete" and len(e["results"]) == 2 and len(calls) == 2
    assert e["results"][0] == stopped["results"][0] and seen[:2] == [(0, 2), (1, 2)]


def test_only_like_compares_with_like(s):
    a = ev.evaluate(s, QAOA, "t", 1, protocol=FAST)
    for other, what in [(ev.evaluate(s, QAOA, "t", 2, protocol=FAST), "p"),
                        (ev.evaluate(s, QAOA, "t", 1, split="held_out", protocol=FAST), "split"),
                        (ev.evaluate(s, QAOA, "t", 1, protocol={**FAST, "seed": 1}), "protocol")]:
        with pytest.raises(ev.NotComparable, match=what):
            ev.compare(a, other)


def _fake(ratios, **kw):
    return {"suite": "x", "split": "dev", "p": 1, "protocol_id": "y", "status": "complete",
            "results": [{"idx": i, "ratio": r} for i, r in enumerate(ratios)], **kw}


def test_paired_statistics_by_hand():
    c = ev.compare(_fake([0.9, 0.8, 0.7, 0.75]), _fake([0.85, 0.8, 0.72, 0.7]))
    d = [0.05, 0.0, -0.02, 0.05]
    mean = sum(d) / 4
    se = (sum((x - mean) ** 2 for x in d) / 3) ** 0.5 / 2
    assert c["mean_d"] == pytest.approx(mean) and c["se"] == pytest.approx(se)
    assert (c["wins"], c["ties"], c["losses"], c["instances"]) == (2, 1, 1, 4)
    with pytest.raises(ev.NotComparable, match="complete"):
        ev.compare(_fake([0.9], status="stopped"), _fake([0.9]))


def test_the_reference_is_evaluated_on_demand_and_cached(s):
    e = ev.evaluate(s, PLUS, "t", 1, protocol=FAST)
    out = ev.versus_reference(s, e)
    assert out["reference"]["recipe"] == ev.recipe_id(QAOA) and not out["reference"]["cached"]
    assert out["comparison"]["mean_d"] < 0 and out["comparison"]["losses"] == 2
    assert ev.versus_reference(s, e)["reference"]["cached"]


def test_unknown_split_and_empty_split_are_refused(s):
    with pytest.raises(ev.EvaluationError) as ei:
        ev.evaluate(s, QAOA, "t", 1, split="test", protocol=FAST)
    assert ei.value.path == "split"
    suites.create(s, {**SPEC, "name": "all-dev", "held_out": 0})
    with pytest.raises(ev.EvaluationError, match="no held_out"):
        ev.evaluate(s, QAOA, "all-dev", 1, split="held_out", protocol=FAST)
