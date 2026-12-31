"""The Pauli-propagation term cap and vacuous bounds are fields, not only notes."""
import json

import anyio
import pytest

import qtless as ql
from qtless import families


def _ising(steps, theta=0.8):
    return families.build({"family": "kicked_ising", "lattice": "heavy_hex", "steps": steps, "theta_h": theta})


def test_term_cap_is_reported_and_the_bound_still_holds():
    c = _ising(4)
    exact = ql.simulate(c, "Z62", device="cpu").expectation  # light cone
    r = ql.simulate(c, "Z62", device="cpu", method="pauliprop", min_coeff=1e-9, max_terms=2000)
    assert r.info["term_cap_hit"] is True and "term cap was hit" in r.exactness.notes
    assert abs(r.expectation - exact) <= r.exactness.bound
    free = ql.simulate(c, "Z62", device="cpu", method="pauliprop", min_coeff=1e-3)
    assert free.info["term_cap_hit"] is False and "cap" not in free.exactness.notes


def test_vacuous_bound_is_flagged_not_informative():
    r = ql.simulate(_ising(4), "Z62", device="cpu", method="pauliprop", min_coeff=0.2)
    assert r.exactness.kind == "bounded" and r.exactness.bound >= 1.0
    assert r.exactness.informative is False and "rules nothing out" in r.exactness.notes
    tight = ql.simulate(_ising(2), "Z62", device="cpu", method="pauliprop", min_coeff=1e-4)
    assert tight.exactness.informative is True


def test_mcp_reply_carries_the_flags():
    pytest.importorskip("mcp")
    from qtless.mcp_server import server

    out = anyio.run(server.call_tool, "run", {
        "circuit": {"family": "kicked_ising", "lattice": "heavy_hex", "steps": 4, "theta_h": 0.8},
        "observable": "Z62", "method": "pauliprop", "min_coeff": 0.2, "device": "cpu"})
    d = out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)
    assert d["exactness"]["informative"] is False and d["info"]["term_cap_hit"] is False
