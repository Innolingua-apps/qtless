import numpy as np
import pytest

from qtless import StateVector, expectation_from_counts, random_circuit

OBS = {"Z0 Z1": 0.7, "Z2": -0.4, "Z0 Z3": 0.5, "": 0.3}


def _state(n=5, seed=3):
    sv = StateVector(n)
    sv.run(random_circuit(n, 4, seed=seed))
    return sv


def test_value_within_4_sigma():
    sv = _state()
    exact = sv.expectation(OBS)
    val, ex = expectation_from_counts(sv.sample(20000, seed=1), OBS)
    assert ex.kind == "sampled" and ex.bound is None and ex.confidence is None
    assert ex.estimate > 0
    assert abs(val - exact) < 4 * ex.estimate


def test_empirical_std_matches_reported():
    sv = _state()
    vals, ses = [], []
    for seed in range(200):
        v, ex = expectation_from_counts(sv.sample(500, seed=seed), OBS)
        vals.append(v)
        ses.append(ex.estimate)
    assert abs(np.std(vals, ddof=1) / np.mean(ses) - 1) < 0.2


def test_identity_only_zero_error():
    val, ex = expectation_from_counts({"00": 30, "11": 70}, {"": 2.5})
    assert val == pytest.approx(2.5) and ex.estimate == 0.0


def test_single_shot_zero_error():
    val, ex = expectation_from_counts({"01": 1}, "Z1")
    assert val == -1.0 and ex.estimate == 0.0


@pytest.mark.parametrize("obs", ["X0", "Z0 Y1"])
def test_non_diagonal_raises(obs):
    with pytest.raises(ValueError):
        expectation_from_counts({"00": 5}, obs)
