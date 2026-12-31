import pytest

import qtless as ql


def test_observable_qubit_out_of_range():
    c = ql.Circuit(2)
    c.h(0)
    with pytest.raises(ValueError, match="uses qubit 5 but the circuit has 2"):
        ql.simulate(c, "Z5")


def test_missing_angle():
    c = ql.Circuit(2)
    with pytest.raises(ValueError, match="angle is missing"):
        c.rz(0)
