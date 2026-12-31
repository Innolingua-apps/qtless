"""The web API's recorded runs and sweeps, their project, and Stop through /api/cancel."""
import threading
import time

import numpy as np
import pytest

from qtless import server
from qtless.store import Store
from qtless.web_routes import runs, sim

QASM = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\nh q[0];\nrx(gamma) q[1];\ncx q[0], q[1];\ncx q[1], q[2];\n'


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


def project_runs(name):
    s = Store()
    try:
        return set(s.project(name)["runs"])
    finally:
        s.close()


def test_run_records_into_the_project():
    r = sim.api_run({"qasm": QASM, "observable": "Z1 Z2", "params": {"gamma": 0.4}, "project": "nb-test"})
    assert r["run_id"]
    assert r["expectation"] == pytest.approx(1.0)  # Z1 Z2 = 1: q2 copies q1
    assert project_runs("nb-test") == {r["run_id"]}


def test_sweep_records_its_values_and_exactness():
    r = sim.api_sweep({"qasm": QASM, "observable": "Z0 Z1", "param": "gamma", "start": 0, "stop": np.pi,
                          "points": 5, "record": True, "project": "nb-test"})
    assert r["exactness"]["kind"] == "exact"
    assert np.allclose(r["y"], np.cos(np.linspace(0, np.pi, 5)), atol=1e-6)  # <Z0 Z1> = cos(gamma)
    s = Store()
    try:
        assert np.allclose(s.load_array(r["run_id"], "sweep_values"), r["y"])
        sweep = s.result(r["run_id"])["info"]["sweep"]
        assert sweep["axes"] == [{"param": "gamma", "start": 0.0, "stop": float(np.pi), "points": 5}]
        assert sweep["min"]["params"]["gamma"] == pytest.approx(np.pi)
    finally:
        s.close()
    assert project_runs("nb-test") == {r["run_id"]}


def test_unrecorded_sweep_has_no_run():
    r = sim.api_sweep({"qasm": QASM, "observable": "Z1", "param": "gamma", "points": 3})
    assert r["run_id"] is None


def test_cancel_stops_a_waiting_run_and_answers_409():
    out = {}

    def go():
        try:
            out["r"] = sim.api_run({"qasm": QASM, "observable": "Z1", "method": "statevector", "job": "j1",
                                       "record": True, "project": "nb-test"})
        except server.ApiError as e:
            out["e"] = e

    with sim._compute_lock:  # the run queues behind "another" simulation
        t = threading.Thread(target=go)
        t.start()
        for _ in range(200):
            if "j1" in sim._jobs:
                break
            time.sleep(0.01)
        assert sim.api_cancel({"job": "j1"}) == {"cancelled": True}
    t.join(10)
    e = out["e"]
    assert e.status == 409 and e.extra["stopped"] is True
    assert e.extra["run_id"] and project_runs("nb-test") == {e.extra["run_id"]}  # the stopped run is kept
    assert "j1" not in sim._jobs
    assert sim.api_cancel({"job": "j1"}) == {"cancelled": False}


def test_runs_list_newest_first_and_filter_by_project():
    a = sim.api_run({"qasm": QASM, "observable": "Z0", "params": {"gamma": 0.1}, "project": "p1"})["run_id"]
    b = sim.api_run({"qasm": QASM, "observable": "Z1", "params": {"gamma": 0.2}, "project": "p2"})["run_id"]
    c = sim.api_run({"qasm": QASM, "observable": "Z2", "params": {"gamma": 0.3}, "project": "p1"})["run_id"]
    assert [r["id"] for r in runs.api_runs({})["runs"]] == [c, b, a]
    out = runs.api_runs({"project": "p1", "limit": 1})
    assert [r["id"] for r in out["runs"]] == [c] and out["total"] == 2
    with pytest.raises(server.ApiError) as err:
        runs.api_runs({"project": "nope"})
    assert err.value.status == 404


def test_a_stored_run_comes_back_with_what_rebuilds_it():
    r = sim.api_run({"qasm": QASM, "observable": "Z1 Z2", "params": {"gamma": 0.4}, "shots": 0,
                        "method": "statevector", "project": "p"})
    got = runs.api_runs_get({"id": r["run_id"]})
    assert got["observable"] == "Z1 Z2" and got["params"] == {"gamma": 0.4} and got["method"] == "statevector"
    assert got["expectation"] == pytest.approx(r["expectation"]) and got["exactness"]["kind"] == "exact"
    again = sim.api_run({"qasm": got["qasm"], "observable": got["observable"], "params": got["params"]})
    assert again["expectation"] == pytest.approx(r["expectation"])  # the stored circuit runs as it was
    with pytest.raises(server.ApiError) as err:
        runs.api_runs_get({"id": "0" * 32})
    assert err.value.status == 404
