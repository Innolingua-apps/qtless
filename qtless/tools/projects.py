"""The project and run-store tools: projects, their problems and notes, the summary, and the
stored runs (query, get, annotate, compare)."""
from __future__ import annotations

import json
from typing import Annotated, Any

from pydantic import Field

from .. import search
from ..store import Store
from .circuits import load_circuit
from .core import Fail, _user_errors, registry


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


@registry.tool(description="Create a project: a named goal that recorded runs and notes gather under. "
                         "Pass project=name to run, sweep or optimize to add their run to it.")
@_user_errors
def project_create(name: Annotated[str, Field(description="Short unique name.")],
                   goal: Annotated[str, Field(description="What the project is trying to find out.")] = "") -> dict:
    if not name.strip():
        raise Fail("invalid_request", "a project needs a name", "pass a short name")
    with Store() as s:
        try:
            s.create_project(name, goal)
        except ValueError as e:
            raise Fail("invalid_request", str(e), "pick another name, or use project_summary on the existing one")
    return {"name": name, "goal": goal}


@registry.tool(description="Name an observable in a project. spec: {\"maxcut\": edges} (sum Z_a Z_b, so the expected "
                         "cut is (|E| - <C>) / 2), {\"ising\": {edges, J, h}} (-J sum ZZ - h sum X) or "
                         "{\"magnetization\": n}. Then pass observable={\"problem\": name} with project=... to "
                         "run, sweep, optimize or plan.")
@_user_errors
def problem_define(project: str, name: str, spec: dict[str, Any]) -> dict:
    from .. import problems

    try:
        obs = problems.observable(spec)
    except ValueError as e:
        raise Fail("invalid_request", str(e), "use one of the spec forms in this tool's description") from None
    with Store() as s:
        try:
            s.define_problem(project, name, spec)
        except ValueError as e:
            raise Fail("invalid_request", str(e), "project_create makes the project first") from None
    return {"project": project, "name": name, "spec": spec, "terms": len(obs.terms), "qubits": obs.max_qubit() + 1}


@registry.tool(description="List a project's named problems with their specs.")
@_user_errors
def problem_list(project: str) -> dict:
    with Store() as s:
        try:
            return {"project": project, "problems": s.problems(project)}
        except ValueError as e:
            raise Fail("invalid_request", str(e), "project_list shows the projects") from None


@registry.tool(description="List projects: name, goal, number of runs.")
@_user_errors
def project_list() -> dict:
    with Store() as s:
        return {"projects": s.projects()}


@registry.tool(description="Add a note to a project. kind: 'note', 'question' (stays open until a later "
                         "'conclusion') or 'conclusion'.")
@_user_errors
def project_note(name: str, text: str,
                 kind: Annotated[str, Field(description="'note', 'question' or 'conclusion'.")] = "note",
                 author: Annotated[str, Field(description="'ai' (default here) or 'human'.")] = "ai") -> dict:
    with Store() as s:
        try:
            return {"id": s.project_note(name, text, kind, author), "name": name, "kind": kind}
        except ValueError as e:
            raise Fail("invalid_request", str(e), "project_list shows the projects; kind is note, question "
                       "or conclusion")


SUMMARY_LATEST = 10
SUMMARY_BEST = 10
SUMMARY_NOTES = 10


@registry.tool(description="One-reply summary of a project: goal, run count, the best (lowest) value per "
                         "observable with its exactness, the latest 10 runs, open questions and conclusions, and "
                         "search runs with decisions waiting for review. "
                         "Read this first when resuming work.")
@_user_errors
def project_summary(name: str) -> dict:
    with Store() as s:
        p = s.project(name)
        ids = set(p["runs"])
        rows = {r["id"]: r for r in s.runs() if r["id"] in ids}
        found = search.summary(s, name)
        waiting = [{"id": r["id"], "status": r["status"], "to_review": n}
                   for r in s.search_runs(name) if (n := s.to_review(r["id"]))]
    ordered = [rows[i] for i in p["runs"] if i in rows]

    def short(r):
        return {"run_id": r["id"], "observable": _clip(r["observable"] or "", 60), "value": r["expectation"],
                "exactness": r["kind"], "bound": r["bound"], "method": r["method"]}

    best: dict = {}
    for r in ordered:
        v = r["expectation"]
        if v is not None and (r["observable"] not in best or v < best[r["observable"]]["expectation"]):
            best[r["observable"]] = r
    top = sorted(best.values(), key=lambda r: r["expectation"])[:SUMMARY_BEST]
    notes = lambda ns: [{"id": n["id"], "author": n["author"], "text": _clip(n["text"], 200)}  # noqa: E731
                        for n in ns[-SUMMARY_NOTES:]]
    return {"name": name, "goal": _clip(p["goal"], 300), "created_at": p["created_at"], "runs": len(p["runs"]),
            "best": [short(r) for r in top], "best_note": "lowest expectation per observable (negate to maximise)",
            "latest": [short(r) | {"created_at": r["created_at"]} for r in ordered[-SUMMARY_LATEST:][::-1]],
            "open_questions": notes(p["open_questions"]),
            "conclusions": notes([n for n in p["notes"] if n["kind"] == "conclusion"]),
            "candidates": found, "search_runs": waiting}


@registry.tool(description="Find stored runs (oldest first). Filters: note (text in any of a run's notes), tag, "
                         "method, circuit (OpenQASM/JSON circuit or its hash), since/until (ISO date or time, UTC). "
                         "Each row: id, created_at, method, expectation, exactness kind, bound, tags. Use to find "
                         "earlier results before repeating a simulation, or to pick runs to compare.")
@_user_errors
def runs_query(note: str | None = None, tag: str | None = None, method: str | None = None,
               circuit: str | dict[str, Any] | None = None, since: str | None = None, until: str | None = None,
               limit: int = 50) -> dict:
    if isinstance(circuit, dict) or (isinstance(circuit, str) and not _is_hash(circuit)):
        circuit = load_circuit(circuit)
    with Store() as s:
        return {"runs": s.runs(note=note, tag=tag, method=method, circuit=circuit, since=since, until=until,
                               limit=limit)}


def _is_hash(text: str) -> bool:
    return len(text) == 64 and all(ch in "0123456789abcdef" for ch in text)


@registry.tool(description="One stored run in full: circuit hash, observable, params, device, plan, exactness, "
                         "result, timings, versions and seed, plus its notes, tags and research thread "
                         "(derived_from chain) as text. Use to see exactly how a stored result was obtained.")
@_user_errors
def run_get(run_id: str) -> dict:
    with Store() as s:
        row = s.get_run(run_id)
        out = {}
        for k, v in row.items():
            try:
                out[k] = json.loads(v) if isinstance(v, str) and v[:1] in "{[" else v
            except ValueError:
                out[k] = v
        summary = s.runs(run_id=run_id)[0]
        out["expectation"], out["tags"] = summary["expectation"], summary["tags"]
        out["notes"] = next(r["notes"] for r in s.chain(run_id) if r["id"] == run_id)
        out["thread"] = s.chain_text(run_id)
        return out


@registry.tool(description="Annotate a stored run: add a note (author 'ai' by default), tags, and/or record that it "
                         "was derived_from an earlier run (builds the research thread run_get shows). Use after a "
                         "recorded run to note what it showed and which run it follows from.")
@_user_errors
def run_annotate(run_id: str, note: str | None = None, tags: list[str] | None = None,
                 derived_from: str | None = None, author: str = "ai") -> dict:
    with Store() as s:
        s.get_run(run_id)
        if note:
            s.add_note(run_id, note, author=author)
        if tags:
            s.tag(run_id, *tags)
        if derived_from:
            s.get_run(derived_from)
            s.link(run_id, derived_from)
        return {"run_id": run_id, "notes_added": int(bool(note)), "tags": s.runs(run_id=run_id)[0]["tags"],
                "derived_from": derived_from}


@registry.tool(description="Compare two stored runs side by side: the fields that differ (method options only where "
                         "they differ) and the difference between their expectations, as rows and as a text table. "
                         "Use to see what changed between two attempts (method, truncation, parameters).")
@_user_errors
def runs_compare(a: str, b: str) -> dict:
    with Store() as s:
        rows = [{"field": f, "a": x, "b": y} for f, x, y in s.compare(a, b)]
        return {"rows": rows, "table": s.compare_table(a, b)}
