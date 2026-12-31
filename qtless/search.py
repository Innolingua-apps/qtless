"""Algorithm search: candidates, the ranked table and decisions.

A candidate is a recipe entered in a project with a name, an optional parent candidate, an author
(ai | human) and a rationale. Its status is the latest decision's verdict, else "proposed".
The ranked table lists the candidates evaluated in one setting (suite, split, p, protocol) by mean
ratio, each against the reference (the built-in QAOA recipe) evaluated in the same setting.
A suggested verdict is computed from named evidence; decisions are stored next to it, append-only.
"""
from __future__ import annotations

from . import evaluate, suites
from .errors import HintedError
from .recipe import QAOA, canonical_json, encodes_assignment, recipe_id, validate

AUTHORS = ("ai", "human")
VERDICTS = ("keep", "discard")
REFERENCE = recipe_id(QAOA)
_HINT = ("a candidate is {name, recipe, parent (optional candidate name), rationale, author: ai | human}; "
         "decide with verdict keep | discard, a reason and the evaluation ids it rests on")


def _margin(d: dict) -> float:
    """Two standard errors, but never below the tie threshold: float noise is not a difference."""
    return max(2 * d["se"], evaluate.TIE)


def equivalent(d: dict) -> bool:
    """A paired comparison tied on every instance: the variant reaches the reference's values."""
    return d["instances"] > 0 and d["ties"] == d["instances"]


EQUIVALENT = "equivalent to the reference on every instance (it adds nothing at the optimum here)"


class SearchError(HintedError):
    """A candidate or decision mistake, with where it is and how to fix it."""

    code, hint = "search_invalid", _HINT


def recipe_diff(a, b, path: str = "") -> list[str]:
    """The JSON paths where two canonical recipes differ (a list element present in only one is
    reported at its index)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            p = f"{path}.{k}" if path else k
            out += recipe_diff(a[k], b[k], p) if k in a and k in b else [p]
        return out
    if isinstance(a, list) and isinstance(b, list):
        out = []
        for i in range(max(len(a), len(b))):
            p = f"{path}[{i}]"
            out += recipe_diff(a[i], b[i], p) if i < len(a) and i < len(b) else [p]
        return out
    return [] if a == b else [path]


def _project_candidates(store, project: str) -> list[dict]:
    try:
        rows = store.candidates(project)
    except ValueError:
        raise SearchError("project", f"there is no project named {project!r}",
                          "create the project first (project_create)") from None
    by_id = {c["id"]: c for c in rows}
    for c in rows:
        parent = by_id.get(c.pop("parent_id"))
        c["parent"] = parent["name"] if parent else None
        c["diff"] = recipe_diff(parent["canonical"], c["canonical"]) if parent else None
        c["status"] = c["decisions"][-1]["verdict"] if c["decisions"] else "proposed"
    return rows


def candidates(store, project: str) -> list[dict]:
    """The project's candidates, oldest first."""
    return _project_candidates(store, project)


def candidate(store, project: str, name: str) -> dict:
    for c in _project_candidates(store, project):
        if c["name"] == name:
            return c
    raise SearchError("candidate", f"there is no candidate named {name!r} in {project!r}",
                      "list the project's candidates, or add this one first")


def add_candidate(store, project: str, name: str, recipe, rationale: str, parent: str | None = None,
                  author: str = "ai", search_run: str | None = None) -> dict:
    """Enter a recipe in a project (RecipeError for a bad recipe); search_run tags it with the search run that proposed it."""
    existing = _project_candidates(store, project)
    if not isinstance(name, str) or not name.strip():
        raise SearchError("name", "a candidate needs a name")
    if any(c["name"] == name for c in existing):
        raise SearchError("name", f"a candidate named {name!r} already exists in {project!r}",
                          "pick another name; a candidate's recipe never changes")
    if author not in AUTHORS:
        raise SearchError("author", f"author is ai or human, not {author!r}")
    if not isinstance(rationale, str) or not rationale.strip():
        raise SearchError("rationale", "a candidate needs a rationale: why it might beat its parent")
    parent_id = None
    if parent is not None:
        match = [c for c in existing if c["name"] == parent]
        if not match:
            raise SearchError("parent", f"there is no candidate named {parent!r} in {project!r}",
                              "the parent is an earlier candidate of the same project, by name")
        parent_id = match[0]["id"]
    if search_run is not None:
        try:
            run_project = store.search_run(search_run)["project"]
        except KeyError:
            raise SearchError("search_run", f"there is no search run {search_run!r}") from None
        if run_project != project:
            raise SearchError("search_run", f"search run {search_run} belongs to project {run_project!r}, not {project!r}")
    canon = validate(recipe)
    rid = recipe_id(canon)
    store.add_recipe(rid, canonical_json(canon))
    store.add_candidate(project, name, rid, parent_id, author, rationale.strip(), search_run=search_run)
    return candidate(store, project, name)


def _setting(e: dict) -> tuple:
    return e["suite"], e["split"], e["p"], e["protocol_id"]


def _reference(store, e: dict) -> dict | None:
    """The newest complete reference evaluation in e's setting."""
    found = store.complete_evaluations(REFERENCE, *_setting(e))
    return found[0] if found else None


def leaderboard(store, project: str, suite: str, p: int, split: str = "dev", protocol=None,
                protocol_id: str | None = None) -> dict:
    """The ranked table for one setting: each candidate's newest complete evaluation there, by mean
    ratio; a row is "not distinguishable" from the one above when their paired difference is within
    two standard errors."""
    if split not in evaluate.SPLITS:
        raise SearchError("split", f"split is dev or held_out, not {split!r}")
    sid = suites.get(store, suite)["id"]
    pid = protocol_id or evaluate.protocol_id(protocol)
    ref = store.complete_evaluations(REFERENCE, sid, split, p, pid)
    ref = ref[0] if ref else None
    rows = []
    for c in _project_candidates(store, project):
        found = store.complete_evaluations(c["recipe"], sid, split, p, pid)
        if not found:
            continue
        e = found[0]
        s = e["summary"]
        rows.append({"name": c["name"], "evaluation": e["id"], "mean_ratio": s["mean_ratio"],
                     "worst_ratio": s["worst_ratio"], "params": s.get("params"),
                     "two_qubit_gates": s.get("two_qubit_gates"), "status": c["status"],
                     "vs_reference": evaluate.compare(e, ref) if ref else None, "_e": e})
        rows[-1]["equivalent_to_reference"] = bool(c["recipe"] != REFERENCE and rows[-1]["vs_reference"]
                                                   and equivalent(rows[-1]["vs_reference"]))
    rows.sort(key=lambda r: -r["mean_ratio"])
    for i, r in enumerate(rows):
        r["not_distinguishable"] = False
        if i:
            d = evaluate.compare(rows[i - 1]["_e"], r["_e"])
            r["not_distinguishable"] = abs(d["mean_d"]) <= _margin(d)
    for r in rows:
        del r["_e"]
    named = [c["name"] for c in _project_candidates(store, project) if c["recipe"] == REFERENCE]
    out = {"setting": {"suite": suite, "split": split, "p": p, "protocol_id": pid},
           "reference": named[0] if named else QAOA["name"], "rows": rows}
    if ref is None:
        out["note"] = (f"no complete evaluation of the reference (QAOA) in this setting; evaluate it on "
                       f"{suite} {split} at p {p} to see differences")
    return out


_EVIDENCE_HINT = ("cite the evaluation ids evaluate returned: the candidate's evaluation, and its reference's "
                  "if you like (the reference's are looked up anyway)")


def _evidence(store, c: dict, evidence) -> list[dict]:
    """The candidate's complete evaluations among the evidence; the reference's may be cited too."""
    if not isinstance(evidence, list) or not evidence:
        raise SearchError("evidence", "name at least one evaluation id of this candidate", _EVIDENCE_HINT)
    out = []
    for eid in evidence:
        e = store.evaluation(eid) if isinstance(eid, str) else None
        if e is None:
            raise SearchError("evidence", f"there is no evaluation {eid!r}", _EVIDENCE_HINT)
        if e["recipe"] not in (c["recipe"], REFERENCE):
            raise SearchError("evidence", f"evaluation {eid} is neither of candidate {c['name']!r} nor of the "
                              "reference", _EVIDENCE_HINT)
        if e["status"] != "complete":
            raise SearchError("evidence", f"evaluation {eid} is {e['status']}; run it again to finish it",
                              "call evaluate again with the same arguments to finish it")
        if e["recipe"] == c["recipe"]:
            out.append(e)
    if not out:
        raise SearchError("evidence", f"no evaluation of candidate {c['name']!r} among the evidence",
                          _EVIDENCE_HINT)
    return out


def _suite_name(store, sid: str) -> str:
    return store.conn.execute("SELECT name FROM suites WHERE id = ?", (sid,)).fetchone()[0]


def suggest(store, project: str, name: str, evidence: list[str]) -> dict:
    """The suggested verdict (keep | discard | undecided) from the named evaluations, with why, and for
    undecided the evaluation that would settle it. Any discarding setting wins over a keeping one."""
    c = candidate(store, project, name)
    evs = _evidence(store, c, evidence)
    dev = [e for e in evs if e["split"] == "dev"]
    if not dev:
        e = evs[0]
        return {"verdict": "undecided", "why": "no dev evaluation among the evidence",
                "settle": f"evaluate on the dev split of {_suite_name(store, e['suite'])} at p {e['p']}"}
    keep = undecided = None
    for e in dev:
        where = f"{_suite_name(store, e['suite'])} at p {e['p']}"
        if encodes_assignment(c["canonical"], e["p"]):
            return {"verdict": "discard", "why": f"the recipe can write a cut into its parameters at p {e['p']}: "
                    "its node steps alone put each qubit into |0> or |1>, so the optimiser can store the "
                    "best cut there without the edge steps, and its ratio says nothing about the circuit"}
        ref = _reference(store, e)
        if ref is None:
            undecided = undecided or {"why": f"the reference has no complete dev evaluation on {where}",
                                      "settle": f"evaluate the reference (QAOA) on the dev split of {where}"}
            continue
        d = evaluate.compare(e, ref)
        cs, rs = e["summary"], ref["summary"]
        if d["mean_d"] < -_margin(d):
            return {"verdict": "discard", "why": f"worse than the reference on dev ({where}): mean d "
                    f"{d['mean_d']:.4f}, SE {d['se']:.4f}", "comparison": d}
        if abs(d["mean_d"]) <= _margin(d):
            costlier = [label for f, label in (("params", "parameters"), ("two_qubit_gates", "two-qubit gates"))
                        if (cs.get(f) or 0) > (rs.get(f) or 0)]
            same = f"; {EQUIVALENT}" if equivalent(d) else ""
            if costlier:
                what = " and ".join(costlier)
                return {"verdict": "discard", "why": f"level with the reference on dev ({where}) but with "
                        f"more {what}{same}", "comparison": d}
            undecided = undecided or {"why": f"level with the reference on dev ({where}) at no extra cost{same}",
                                      "settle": "evaluate on the medium suite (3reg-medium) or at another p"}
            continue
        held = [h for h in evs if h["split"] == "held_out" and (h["suite"], h["p"], h["protocol_id"]) ==
                (e["suite"], e["p"], e["protocol_id"])]
        if not held:
            undecided = undecided or {"why": f"better than the reference on dev ({where}); not confirmed",
                                      "settle": f"evaluate the candidate on the held_out split of {where}"}
            continue
        href = _reference(store, held[0])
        if href is None:
            undecided = undecided or {"why": f"the reference has no complete held_out evaluation on {where}",
                                      "settle": f"evaluate the reference (QAOA) on the held_out split of {where}"}
            continue
        h = evaluate.compare(held[0], href)
        if h["mean_d"] > 0:
            keep = keep or {"why": f"better than the reference on dev ({where}): mean d {d['mean_d']:.4f}, "
                            f"SE {d['se']:.4f}; held_out mean d {h['mean_d']:.4f}", "comparison": d}
        else:
            undecided = undecided or {"why": f"better on dev ({where}) but not on held_out (mean d "
                                      f"{h['mean_d']:.4f})",
                                      "settle": "evaluate on the medium suite (3reg-medium) or at another p"}
    if keep:
        return {"verdict": "keep", **keep}
    return {"verdict": "undecided", **undecided}


def decide(store, project: str, name: str, verdict: str, reason: str, evidence: list[str],
           author: str = "ai", search_run: str | None = None) -> dict:
    """Store a decision (append-only) with the verdict suggested at the time; the latest sets the status."""
    if verdict not in VERDICTS:
        raise SearchError("verdict", f"verdict is keep or discard, not {verdict!r}")
    if not isinstance(reason, str) or not reason.strip():
        raise SearchError("reason", "a decision needs a reason")
    if author not in AUTHORS:
        raise SearchError("author", f"author is ai or human, not {author!r}")
    suggested = suggest(store, project, name, evidence)
    c = candidate(store, project, name)
    store.add_decision(c["id"], verdict, reason.strip(), list(evidence), suggested, author, search_run=search_run)
    return {"decision": candidate(store, project, name)["decisions"][-1], "suggested": suggested}


def overturn(store, project: str, decision_id: int, reason: str, by: str = "human",
             reviewed_by: str | None = None) -> dict:
    """Overturn an agent's decision: `by` decides the opposite on the same evidence,
    with its reason, and the agent's decision is marked reviewed, in one transaction."""
    if not isinstance(reason, str) or not reason.strip():
        raise SearchError("reason", "an overturn needs a reason")
    d = store.decision(decision_id)
    found = [c for c in _project_candidates(store, project) if c["id"] == d["candidate"]]
    if not found:
        raise SearchError("decision", f"decision {decision_id} is not on a candidate of {project!r}")
    name = found[0]["name"]
    latest = candidate(store, project, name)["decisions"][-1]["id"]
    if latest != decision_id:
        raise SearchError("decision", f"decision {decision_id} is not the latest of {name!r}; a newer one (#{latest}) stands",
                          f"overturn decision {latest} instead")
    verdict = "discard" if d["verdict"] == "keep" else "keep"
    suggested = suggest(store, project, name, d["evidence"])
    store.overturn_decision(decision_id, verdict=verdict, reason=reason.strip(), suggested=suggested, by=by,
                            reviewed_by=reviewed_by)
    return {"decision": candidate(store, project, name)["decisions"][-1], "suggested": suggested}


def summary(store, project: str) -> dict:
    """Kept candidates with their best evaluation (highest mean ratio, any setting), and the undecided
    (proposed) ones."""
    kept, undecided = [], []
    for c in _project_candidates(store, project):
        if c["status"] == "keep":
            evs = store.complete_evaluations(c["recipe"])
            best = max(evs, key=lambda e: e["summary"]["mean_ratio"]) if evs else None
            kept.append({"name": c["name"], "rationale": c["rationale"], "best": best and {
                "evaluation": best["id"], "suite": _suite_name(store, best["suite"]), "split": best["split"],
                "p": best["p"], "mean_ratio": best["summary"]["mean_ratio"],
                "worst_ratio": best["summary"]["worst_ratio"]}})
        elif c["status"] == "proposed":
            undecided.append({"name": c["name"], "parent": c["parent"], "rationale": c["rationale"]})
    return {"kept": kept, "undecided": undecided}
