"""Candidates, the ranked table and decisions."""
import uuid

import pytest

from qtless import search, store, suites
from qtless.recipe import QAOA, canonical_json, recipe_id, validate
from qtless.search import SearchError

SPEC = {"suite": 1, "name": "t", "graphs": {"kind": "ring", "n": [4, 5, 6, 7]}, "held_out": 0.25}
MA = {"recipe": 1, "name": "ma", "init": [{"gate": "h", "on": "nodes"}],
      "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"},
                {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}
XY = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
      "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"},
                {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"},
                {"gate": "rxx", "on": "edges", "angle": "beta{l}"}]}
CHEAP = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
         "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}"},
                   {"gate": "rx", "on": "nodes", "angle": "2*beta"}]}


@pytest.fixture
def s(tmp_path):
    st = store.Store(tmp_path)
    st.create_project("maxcut", "find better QAOA")
    suites.create(st, SPEC)
    yield st
    st.close()


def _eval(s, recipe, ratios, split="dev", p=1, params=2, two_qubit=5, protocol_id="proto", status="complete"):
    """A hand-made evaluation row (instances 0.. of the split)."""
    rid = recipe_id(recipe)
    s.add_recipe(rid, canonical_json(recipe))
    e = {"id": uuid.uuid4().hex, "recipe": rid, "suite": s.suite("t")["id"], "split": split, "p": p,
         "protocol": {}, "protocol_id": protocol_id, "version": "test",
         "results": [{"idx": i, "ratio": r} for i, r in enumerate(ratios)],
         "summary": {"mean_ratio": sum(ratios) / len(ratios), "worst_ratio": min(ratios), "params": params,
                     "two_qubit_gates": two_qubit, "instances": len(ratios)},
         "status": status, "seconds": 1.0,
         "created_at": f"2026-10-11T00:00:{len(s.conn.execute('SELECT * FROM evaluations').fetchall()):02d}"}
    s.add_evaluation(e)
    return e["id"]


def test_add_and_show_a_candidate_with_its_parent_diff(s):
    search.add_candidate(s, "maxcut", "qaoa", QAOA, rationale="the baseline", author="human")
    c = search.add_candidate(s, "maxcut", "ma-qaoa", MA, parent="qaoa", rationale="one angle per edge")
    assert c["name"] == "ma-qaoa" and c["parent"] == "qaoa" and c["author"] == "ai" and c["status"] == "proposed"
    assert c["recipe"] == recipe_id(MA) and c["canonical"] == validate(MA)
    assert c["diff"] == ["layer[0].angle"]
    assert search.add_candidate(s, "maxcut", "xy", XY, parent="qaoa", rationale="r")["diff"] == ["layer[2]"]
    assert [x["name"] for x in search.candidates(s, "maxcut")] == ["qaoa", "ma-qaoa", "xy"]
    assert search.candidate(s, "maxcut", "qaoa")["diff"] is None


@pytest.mark.parametrize("kw, path, why", [
    ({"name": "qaoa"}, "name", "already"),
    ({"name": ""}, "name", "name"),
    ({"parent": "nope"}, "parent", "no candidate"),
    ({"rationale": " "}, "rationale", "rationale"),
    ({"author": "bot"}, "author", "ai"),
    ({"project": "nope"}, "project", "no project"),
])
def test_candidate_errors(s, kw, path, why):
    search.add_candidate(s, "maxcut", "qaoa", QAOA, rationale="r")
    args = {"project": "maxcut", "name": "new", "recipe": MA, "rationale": "r", **kw}
    with pytest.raises(SearchError, match=why) as ei:
        search.add_candidate(s, **args)
    assert ei.value.path == path and ei.value.hint


def test_a_bad_recipe_is_a_recipe_error(s):
    from qtless.recipe import RecipeError

    with pytest.raises(RecipeError):
        search.add_candidate(s, "maxcut", "bad", {"recipe": 1}, rationale="r")


def test_the_ranked_table(s):
    for name, rec in (("qaoa", QAOA), ("ma", MA), ("xy", XY), ("cheap", CHEAP)):
        search.add_candidate(s, "maxcut", name, rec, rationale="r")
    _eval(s, QAOA, [0.80, 0.82, 0.84])
    _eval(s, MA, [0.90, 0.92, 0.94], params=8)
    _eval(s, XY, [0.899, 0.92, 0.94])  # within noise of MA
    _eval(s, CHEAP, [0.70, 0.71, 0.75])
    _eval(s, CHEAP, [0.99, 0.99, 0.99], p=2)  # another setting: not in this table
    t = search.leaderboard(s, "maxcut", "t", 1, protocol_id="proto")
    assert [r["name"] for r in t["rows"]] == ["ma", "xy", "qaoa", "cheap"]
    ma, xy, qaoa, cheap = t["rows"]
    assert ma["mean_ratio"] == pytest.approx(0.92) and ma["params"] == 8 and ma["status"] == "proposed"
    assert ma["vs_reference"]["mean_d"] == pytest.approx(0.10) and ma["vs_reference"]["wins"] == 3
    assert qaoa["vs_reference"]["mean_d"] == 0 and qaoa["vs_reference"]["ties"] == 3
    assert not ma["not_distinguishable"] and xy["not_distinguishable"]
    assert not qaoa["not_distinguishable"] and not cheap["not_distinguishable"]
    assert t["reference"] == "qaoa" and t["setting"] == {"suite": "t", "split": "dev", "p": 1, "protocol_id": "proto"}


def test_the_table_without_a_reference_evaluation(s):
    search.add_candidate(s, "maxcut", "ma", MA, rationale="r")
    _eval(s, MA, [0.9, 0.9, 0.9])
    t = search.leaderboard(s, "maxcut", "t", 1, protocol_id="proto")
    assert t["rows"][0]["vs_reference"] is None and "reference" in t["note"]


def _decide_setup(s, cand, dev, held=None, ref_dev=(0.80, 0.82, 0.84), ref_held=(0.8,), **kw):
    search.add_candidate(s, "maxcut", "c", cand, rationale="r")
    ev = [_eval(s, cand, dev, **kw)]
    _eval(s, QAOA, list(ref_dev))
    if held is not None:
        ev.append(_eval(s, cand, held, split="held_out", **kw))
        _eval(s, QAOA, list(ref_held), split="held_out")
    return ev


def test_suggest_keep_needs_dev_and_held_out(s):
    ev = _decide_setup(s, MA, [0.90, 0.93, 0.94], held=[0.85])
    out = search.suggest(s, "maxcut", "c", ev)
    assert out["verdict"] == "keep"


def test_suggest_undecided_without_held_out(s):
    ev = _decide_setup(s, MA, [0.90, 0.93, 0.94])
    out = search.suggest(s, "maxcut", "c", ev)
    assert out["verdict"] == "undecided" and "held_out" in out["settle"]


def test_suggest_undecided_when_held_out_disagrees(s):
    ev = _decide_setup(s, MA, [0.90, 0.93, 0.94], held=[0.75])
    out = search.suggest(s, "maxcut", "c", ev)
    assert out["verdict"] == "undecided" and "held_out" in out["why"]


def test_suggest_discard_when_worse(s):
    ev = _decide_setup(s, MA, [0.70, 0.71, 0.72])
    assert search.suggest(s, "maxcut", "c", ev)["verdict"] == "discard"


def test_suggest_discard_when_level_but_costlier(s):
    ev = _decide_setup(s, MA, [0.80, 0.83, 0.83], params=8)
    out = search.suggest(s, "maxcut", "c", ev)
    assert out["verdict"] == "discard" and "parameters" in out["why"]


def test_suggest_undecided_when_level_and_not_costlier(s):
    ev = _decide_setup(s, CHEAP, [0.80, 0.83, 0.83], params=2)
    out = search.suggest(s, "maxcut", "c", ev)
    assert out["verdict"] == "undecided" and ("medium" in out["settle"] or "p" in out["settle"])


def test_suggest_without_a_reference_or_dev_evidence(s):
    search.add_candidate(s, "maxcut", "c", MA, rationale="r")
    ev = _eval(s, MA, [0.9, 0.9, 0.9])
    out = search.suggest(s, "maxcut", "c", [ev])
    assert out["verdict"] == "undecided" and "reference" in out["settle"]
    held = _eval(s, MA, [0.9], split="held_out")
    assert "dev" in search.suggest(s, "maxcut", "c", [held])["settle"]


def test_evidence_must_be_the_candidates_complete_evaluations(s):
    search.add_candidate(s, "maxcut", "c", MA, rationale="r")
    other = _eval(s, QAOA, [0.8, 0.8, 0.8])
    stopped = _eval(s, MA, [0.8], status="stopped")
    for bad in ([other], [stopped], ["nope"], []):
        with pytest.raises(SearchError) as ei:
            search.suggest(s, "maxcut", "c", bad)
        assert ei.value.path == "evidence"


def test_decisions_are_appended_and_set_the_status(s):
    ev = _decide_setup(s, MA, [0.70, 0.71, 0.72])
    d1 = search.decide(s, "maxcut", "c", "keep", "I think the held-out will differ", ev, author="human")
    assert d1["suggested"]["verdict"] == "discard" and d1["decision"]["verdict"] == "keep"
    assert search.candidate(s, "maxcut", "c")["status"] == "keep"
    search.decide(s, "maxcut", "c", "discard", "worse than qaoa on dev", ev)
    c = search.candidate(s, "maxcut", "c")
    assert c["status"] == "discard" and [d["verdict"] for d in c["decisions"]] == ["keep", "discard"]
    with pytest.raises(SearchError) as ei:
        search.decide(s, "maxcut", "c", "maybe", "r", ev)
    assert ei.value.path == "verdict"
    with pytest.raises(SearchError) as ei:
        search.decide(s, "maxcut", "c", "keep", "", ev)
    assert ei.value.path == "reason"


def test_the_summary_lists_kept_and_undecided(s):
    ev = _decide_setup(s, MA, [0.90, 0.93, 0.94], held=[0.85])
    search.decide(s, "maxcut", "c", "keep", "better on dev, confirmed on held-out", ev)
    search.add_candidate(s, "maxcut", "xy", XY, rationale="r")
    _eval(s, MA, [0.95, 0.95, 0.95], p=2)
    out = search.summary(s, "maxcut")
    assert [k["name"] for k in out["kept"]] == ["c"] and out["kept"][0]["best"]["p"] == 2
    assert out["kept"][0]["best"]["mean_ratio"] == pytest.approx(0.95)
    assert [u["name"] for u in out["undecided"]] == ["xy"]


def test_the_project_summary_tool_shows_candidates(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    from qtless import tools

    st = store.Store()
    try:
        st.create_project("p", "g")
        search.add_candidate(st, "p", "qaoa", QAOA, rationale="baseline")
    finally:
        st.close()
    out = tools.project_summary("p")
    assert out["candidates"] == {"kept": [], "undecided": [{"name": "qaoa", "parent": None, "rationale": "baseline"}]}


def test_rounding_noise_is_level_not_worse(s):
    """A variant equal to the reference up to float noise is level: not worse, not distinguishable."""
    search.add_candidate(s, "maxcut", "qaoa", QAOA, rationale="r")
    search.add_candidate(s, "maxcut", "c", CHEAP, rationale="r")
    _eval(s, QAOA, [0.80, 0.82, 0.84])
    ev = _eval(s, CHEAP, [0.80 - 2e-16, 0.82 - 3e-16, 0.84 - 2e-16], params=3)
    out = search.suggest(s, "maxcut", "c", [ev])
    assert out["verdict"] == "discard" and "level" in out["why"]
    t = search.leaderboard(s, "maxcut", "t", 1, protocol_id="proto")
    assert t["rows"][1]["not_distinguishable"]


def test_the_reference_evaluations_count_as_evidence(s):
    """Citing the reference's evaluation next to the candidate's is allowed."""
    search.add_candidate(s, "maxcut", "c", MA, rationale="r")
    mine = _eval(s, MA, [0.70, 0.71, 0.72])
    ref = _eval(s, QAOA, [0.80, 0.82, 0.84])
    out = search.decide(s, "maxcut", "c", "discard", "worse", [mine, ref])
    assert out["suggested"]["verdict"] == "discard" and out["decision"]["evidence"] == [mine, ref]
    with pytest.raises(SearchError) as ei:  # the reference alone says nothing about the candidate
        search.suggest(s, "maxcut", "c", [ref])
    assert ei.value.path == "evidence" and "evaluate returned" in ei.value.hint
    search.add_candidate(s, "maxcut", "x", XY, rationale="r")
    other = _eval(s, XY, [0.8, 0.8, 0.8])
    with pytest.raises(SearchError) as ei:  # a third recipe's evaluation is still refused
        search.suggest(s, "maxcut", "c", [mine, other])
    assert "evaluate returned" in ei.value.hint


def test_a_variant_tied_on_every_instance_is_flagged_equivalent(s):
    """A candidate equal to the reference on every instance is equivalent; a near tie is not."""
    for name, rec in (("qaoa", QAOA), ("same", CHEAP), ("near", XY)):
        search.add_candidate(s, "maxcut", name, rec, rationale="r")
    _eval(s, QAOA, [0.80, 0.82, 0.84])
    same = _eval(s, CHEAP, [0.80 - 1e-15, 0.82, 0.84 + 1e-15], params=3)
    _eval(s, XY, [0.80, 0.82, 0.8401])
    rows = {r["name"]: r for r in search.leaderboard(s, "maxcut", "t", 1, protocol_id="proto")["rows"]}
    assert rows["same"]["equivalent_to_reference"] and not rows["near"]["equivalent_to_reference"]
    assert not rows["qaoa"]["equivalent_to_reference"]  # the reference itself is not flagged
    out = search.suggest(s, "maxcut", "same", [same])
    assert out["verdict"] == "discard" and "equivalent to the reference on every instance" in out["why"]
    assert search.equivalent({"ties": 3, "instances": 3}) and not search.equivalent({"ties": 2, "instances": 3})


def test_a_recipe_that_writes_the_cut_into_its_parameters_is_never_suggested_keep(s):
    final_ry = {**MA, "final": [{"gate": "ry", "on": "nodes", "angle": "theta{v}"}]}
    ev = _decide_setup(s, final_ry, [1.0, 1.0, 1.0], held=[1.0])
    out = search.suggest(s, "maxcut", "c", ev)
    assert out["verdict"] == "discard" and "into its parameters" in out["why"]
