"""The sweep tool."""
import json
import time

import anyio
import numpy as np
import pytest

pytest.importorskip("mcp")

import qtless as ql  # noqa: E402
from qtless import qasm  # noqa: E402


def call(name, **args):
    from mcp.server.mcpserver.exceptions import ToolError

    from qtless.mcp_server import server

    try:
        out = anyio.run(server.call_tool, name, args)
    except ToolError as e:  # in process, a tool's error is raised rather than returned
        raise RuntimeError(str(e)) from e
    text = out.content[0].text if out.content else ""
    if out.is_error:
        raise RuntimeError(text)
    return out.structured_content if out.structured_content is not None else json.loads(text)


def _qaoa_ring(n=6):
    c = ql.Circuit(n)
    for q in range(n):
        c.h(q)
    for q in range(n):
        c.rzz(ql.Param("gamma", 2.0), q, (q + 1) % n)
    for q in range(n):
        c.rx(ql.Param("beta", 2.0), q)
    return c


OBS = " + ".join(f"Z{q} Z{(q + 1) % 6}" for q in range(6))


def test_2d_qaoa_landscape_20x20_in_one_call():
    c = _qaoa_ring()
    t = time.perf_counter()
    out = call("sweep", circuit=qasm.dumps(c), observable=OBS, device="cpu",
               axes=[{"param": "gamma", "start": 0, "stop": np.pi / 2, "points": 20},
                     {"param": "beta", "start": 0, "stop": np.pi / 2, "points": 20}])
    assert time.perf_counter() - t < 30
    vals = np.array(out["values"])
    assert vals.shape == (20, 20) and out["how"].startswith("one batched")
    for i, j in [(0, 0), (3, 17), (19, 19), (11, 4)]:
        g, b = out["axes"][0]["values"][i], out["axes"][1]["values"][j]
        want = ql.simulate(c, OBS, params={"gamma": g, "beta": b}, device="cpu", dtype=np.complex128).expectation
        assert vals[i, j] == pytest.approx(want, abs=1e-5)
    lo = out["min"]
    assert lo["value"] == pytest.approx(vals.min()) and set(lo["params"]) == {"gamma", "beta"}


def test_1d_sweep_with_a_fixed_parameter_is_recorded_as_one_run(tmp_path, monkeypatch):
    # One store entry per sweep, values saved with it
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    out = call("sweep", circuit=qasm.dumps(_qaoa_ring()), observable="Z0 Z1", device="cpu", params={"beta": 0.3},
               axes=[{"param": "gamma", "start": 0, "stop": 1, "points": 5}], record=True)
    assert len(out["values"]) == 5 and out["run_id"]
    from qtless.store import Store

    s = Store(tmp_path)
    assert [r["id"] for r in s.runs()] == [out["run_id"]]
    assert np.allclose(s.load_array(out["run_id"], "sweep_values"), out["values"], atol=1e-6)
    got = call("run_get", run_id=out["run_id"])
    assert got["expectation"] == pytest.approx(out["min"]["value"])
    assert got["tags"] == ["sweep"] and got["result"]["info"]["sweep"]["values_file"] == "sweep_values"


def test_large_sweep_replies_with_a_summary(tmp_path, monkeypatch):
    # A 41x41 sweep returned 118k characters, which the client rejected
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    axes = [{"param": "gamma", "start": 0, "stop": 3.14159, "points": 41},
            {"param": "beta", "start": 0, "stop": 3.14159, "points": 41}]
    out = call("sweep", circuit=qasm.dumps(_qaoa_ring()), observable=OBS, device="cpu", axes=axes, record=True)
    assert len(json.dumps(out)) < 10_000
    assert out["values"] is None and len(out["lowest"]) == 10
    assert out["lowest"][0] == out["min"] and out["exactness"]["kind"] == "exact"
    full = call("sweep", circuit=qasm.dumps(_qaoa_ring()), observable=OBS, device="cpu", axes=axes, detail="full")
    vals = np.array(full["values"])
    assert vals.shape == (41, 41) and vals.min() == pytest.approx(out["min"]["value"])
    from qtless.store import Store

    assert Store(tmp_path).load_array(out["run_id"], "sweep_values").shape == (41, 41)


@pytest.mark.parametrize("bad, msg", [
    ({"axes": [{"param": "nope", "start": 0, "stop": 1, "points": 3}]}, "nope"),
    ({"axes": [{"param": "gamma", "start": 0, "stop": 1, "points": 3}]}, "beta"),  # beta has no value
    ({"axes": [{"param": "gamma", "start": 0, "stop": 1, "points": 200},
               {"param": "beta", "start": 0, "stop": 1, "points": 200}]}, "points"),
])
def test_bad_sweeps_say_what_is_wrong(bad, msg):
    with pytest.raises(RuntimeError, match=msg):
        call("sweep", circuit=qasm.dumps(_qaoa_ring()), observable="Z0", device="cpu", **bad)
