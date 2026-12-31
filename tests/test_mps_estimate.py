"""The planner states how long a truncated MPS run will take."""
import pytest

from qtless import families
from qtless.pauli import PauliSum
from qtless.planner import make_plan, mps_seconds, mps_work


def _hh(steps):
    return families.build({"family": "kicked_ising", "lattice": "heavy_hex", "steps": steps, "theta_h": 0.4})


def test_swap_routing_counts_updates():
    c = families.build({"family": "ghz", "n": 5})  # cx 0-1, 1-2, 2-3, 3-4: all adjacent
    assert mps_work(c, 64)[0] == 4
    far = families.build({"family": "qaoa_maxcut", "edges": [[0, 4]], "layers": 1, "gamma": 0.3, "beta": 0.2})
    assert mps_work(far, 64)[0] >= 7  # 2 * (4 - 0) - 1 per two-qubit gate


def test_estimate_tracks_the_measured_heavy_hex_times():
    # measured on the GPU (bench/mps_cost.py): 1 step 2.5 s, 3 steps 83 s at bond 64
    assert 2.5 / 3 <= mps_seconds(_hh(1), 64) <= 2.5 * 3
    assert 83 / 3 <= mps_seconds(_hh(3), 64) <= 83 * 3
    assert mps_seconds(_hh(20), 64) > mps_seconds(_hh(20), 16)


def test_plans_quote_the_estimate():
    c = _hh(20)
    plan = make_plan(c, None, shots=100, device="cpu", max_bond=64)
    assert plan.method == "mps" and "on a GPU" in plan.reason
    assert plan.details["estimated_seconds_gpu"] == pytest.approx(mps_seconds(c, 64), rel=0.01)
    alt = make_plan(c, PauliSum.parse("Z62"), device="cpu", max_bond=64).alternatives[-1]
    assert alt.startswith("approximate MPS at bond 64: about")
