"""The web routes and the MCP tools run on one implementation. The request checks and the
noise routing live in `api`, the sweep in `sweep.py`, project creation in the store, the counts
shape in `fmt` and the stored observable in `PauliSum`. The source checks pin that the copies are gone."""
from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import numpy as np
import pytest

import qtless as ql
from qtless import api, fmt, qasm, sweep
from qtless.device import get_device
from qtless.pauli import PauliSum
from qtless.planner import Plan, make_plan
from qtless.store import Store
from qtless.web_routes import sim

SRC = Path(ql.__file__).parent
QASM = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\nh q[0];\nrx(gamma) q[1];\ncx q[0], q[1];\ncx q[1], q[2];\n'


def bell():
    c = ql.Circuit(2)
    c.h(0)
    c.cx(0, 1)
    return c


def src(name):
    return (SRC / name).read_text()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


# -- the request checks ---------------------------------------------------------
def test_check_request_names_each_mistake():
    c = bell()
    with pytest.raises(api.RequestError, match="observable, shots, or both") as e:
        api.check_request(c, None, None)
    assert e.value.code == "nothing_requested" and isinstance(e.value, ValueError)
    with pytest.raises(api.RequestError, match="^observable: ") as e:
        api.check_request(c, "Q0", None)
    assert e.value.code == "observable_invalid"
    with pytest.raises(api.RequestError, match="observable uses qubit 5 but the circuit has 2") as e:
        api.check_request(c, "Z5", 10)
    assert e.value.code == "observable_invalid"
    assert api.check_request(c, "Z0 Z1", None).terms == [(1.0, {0: "Z", 1: "Z"})]
    assert api.check_request(c, None, 10) is None
    with pytest.raises(api.RequestError, match="observable, shots, or both"):
        api.check_request(c, None, 0)


def test_every_surface_checks_the_request_through_api():
    for name in ("web_routes/sim.py", "tools/sim.py"):
        s = src(name)
        assert "max_qubit()" not in s and "ask for an observable" not in s and "check_request(" in s, name


# -- the noise routing ----------------------------------------------------------
def test_plan_for_routes_noise_as_simulate_does():
    c, dev, obs = bell(), get_device("cpu"), PauliSum.parse("Z0 Z1")
    assert api.plan_for(c, obs, None, dev).method == make_plan(c, obs, None, dev).method
    p = api.plan_for(c, obs, None, dev, depolarizing=0.1)
    assert (p.method, p.exact) == ("pauliprop", False) and "Pauli propagation" in p.reason
    p = api.plan_for(c, None, 10, dev, depolarizing=0.1)
    assert p.method == "trajectories" and p.details == {"trajectories": 200} and "depolarizing 0.1" in p.reason
    p = api.plan_for(c, obs, None, dev, method="statevector")
    assert (p.method, p.exact, p.reason) == ("statevector", True, "chosen by user")
    with pytest.raises(ValueError, match="cannot sample shots"):
        api.plan_for(c, None, 10, dev, method="pauliprop")
    with pytest.raises(ValueError, match="simulates noise"):
        api.plan_for(c, obs, None, dev, method="trajectories")


def test_web_plan_reads_the_routing_from_api():
    web = {"qasm": "qreg q[2]; h q[0]; cx q[0], q[1];", "observable": "Z0 Z1", "depolarizing": 0.1, "device": "cpu"}
    p = sim.api_plan(web)["plan"]
    assert p["method"] == "pauliprop" and "Pauli propagation" in p["reason"]
    p = sim.api_plan({**web, "observable": "", "shots": 100})["plan"]
    assert p["method"] == "trajectories" and p["details"] == {"trajectories": "200"}
    s = src("web_routes/sim.py")
    assert "pauliprop" not in s and "trajectories" not in s and "plan_for(" in s


# -- the sweep ------------------------------------------------------------------
def test_sweep_points_batches_when_it_fits():
    c, obs, xs = qasm.parse(QASM), PauliSum.parse("Z0 Z1"), np.linspace(0, np.pi, 5)
    ys, ex, how = sweep.points(c, obs, ["gamma"], [xs], {}, get_device("cpu"))
    assert np.allclose(ys, np.cos(xs), atol=1e-6) and ex.kind == "exact"  # <Z0 Z1> = cos(gamma)
    assert how == "one batched state-vector pass (5 circuits at once), exact up to complex64 rounding"


def test_sweep_points_keeps_the_worst_exactness(monkeypatch):
    c, obs, xs = qasm.parse(QASM), PauliSum.parse("Z0 Z1"), np.linspace(0, 1, 3)
    kinds = iter([api.Exactness("exact"), api.Exactness("bounded", bound=0.01), api.Exactness("bounded", bound=0.1)])

    def fake(circuit, observable, **kw):
        return api.Result(Plan("statevector", True, "fake", 0, "cpu"), expectation=kw["params"]["gamma"],
                          exactness=next(kinds))

    monkeypatch.setattr(sweep, "simulate", fake)
    tiny = dataclasses.replace(get_device("cpu"), memory_bytes=0)  # nothing fits: point by point
    ys, ex, how = sweep.points(c, obs, ["gamma"], [xs], {}, tiny)
    assert ys.tolist() == xs.tolist() and (ex.kind, ex.bound) == ("bounded", 0.1)
    assert how == "3 separate runs: statevector (bounded), statevector (exact); exactness is the worst point's"


def test_web_and_tools_sweep_on_one_implementation(home):
    r = sim.api_sweep({"qasm": QASM, "observable": "Z0 Z1", "param": "gamma", "start": 0, "stop": np.pi,
                       "points": 5, "device": "cpu"})
    xs = np.linspace(0, np.pi, 5)
    ys, ex, how = sweep.points(qasm.parse(QASM), PauliSum.parse("Z0 Z1"), ["gamma"], [xs], {}, get_device("cpu"))
    assert r["how"] == how and r["exactness"] == ex.as_dict() and r["y"] == ys.tolist() and r["x"] == xs.tolist()
    for name in ("web_routes/sim.py", "tools/sim.py"):
        s = src(name)
        assert "rank = {" not in s and "def _record_sweep" not in s and "def _sweep_points" not in s, name
        assert "def points_" not in s and re.search(r"sweeps?\.points\(", s) and re.search(r"sweeps?\.record\(", s), name


def test_sweep_record_stores_one_run(home):
    c, xs = qasm.parse(QASM), np.linspace(0, np.pi, 5)
    ys = np.cos(xs)
    lo, hi = sweep.point(["gamma"], [xs], ys, 4), sweep.point(["gamma"], [xs], ys, 0)
    assert lo == {"params": {"gamma": sweep.g(np.pi)}, "value": -1.0} and hi["value"] == 1.0
    rid = sweep.record(c, "Z0 Z1", ["gamma"], [xs], ys, {}, get_device("cpu"), api.Exactness("exact"), "how it ran",
                       lo, hi, 0.5)
    with Store() as s:
        res = s.result(rid)
        assert res["info"]["sweep"] == {"axes": [{"param": "gamma", "start": 0.0, "stop": float(np.pi), "points": 5}],
                                        "min": lo, "max": hi, "how": "how it ran", "values_file": "sweep_values"}
        assert res["expectation"] == -1.0 and np.allclose(s.load_array(rid, "sweep_values"), ys)
        assert s.runs(run_id=rid)[0]["tags"] == ["sweep"]


# -- projects, counts, the stored observable -------------------------------------
def test_ensure_project_creates_once(home):
    with Store() as s:
        assert s.ensure_project("p", "the goal") is True
        assert s.ensure_project("p", "another goal") is False
        assert [(p["name"], p["goal"]) for p in s.projects()] == [("p", "the goal")]
    for name in ("web_routes/sim.py", "tools/sim.py", "chat.py", "tools/search_tools.py"):
        s = src(name)
        assert "create_project(" not in s and "ensure_project(" in s, name


def test_counts_shape_is_shared():
    assert fmt.counts({"00": 5, "11": 3, "01": 1}, top=2) == {"counts": [("00", 5), ("11", 3)], "distinct": 3, "shots": 9}
    assert fmt.counts({}) == {"counts": [], "distinct": 0, "shots": 0}
    for name in ("web_routes/sim.py", "tools/sim.py", "web_routes/chat.py"):
        s = src(name)
        assert '"distinct"' not in s and "fmt.counts(" in s, name


def test_pauli_sum_reads_the_stored_form():
    stored = '[[1, {"0": "Z", "1": "Z"}], [0.5, {"2": "X"}]]'
    assert PauliSum.from_json(stored).terms == [(1, {0: "Z", 1: "Z"}), (0.5, {2: "X"})]
    assert PauliSum.from_json(None) is None
    assert fmt.obs_text(stored) == "Z0 Z1 + 0.5*X2"
    for name in ("store.py", "tools/sim.py"):
        assert "int(q)" not in src(name), name
