"""The algorithm-search tools: recipes, suites, candidates and their evaluations, the leaderboard,
decisions, and the autonomous search runs."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import Context
from pydantic import Field

from .. import jobs, search, suites
from ..device import get_device
from ..errors import parse_error
from ..recipe import build as build_recipe
from ..recipe import encodes_assignment, recipe_id
from ..recipe import validate as validate_recipe
from ..store import Store
from .core import Fail, _user_errors, registry, review_channel, search_run
from .jobs_async import _job
from .sim import DeviceArg, TimeoutArg

# -- algorithm search ----------
RecipeArg = Annotated[dict[str, Any], Field(
    description="A circuit recipe {\"recipe\": 1, \"init\"?: [steps], \"layer\": [steps]}; a step is {\"gate\", "
                "\"on\": \"nodes\" | \"edges\", \"angle\"?: '2*w*gamma{l}'}; recipe_help has the grammar.")]
SuiteArg = Annotated[str, Field(description="Suite name: 3reg-small, 3reg-medium or one made with suite_create.")]
SplitArg = Annotated[str, Field(description="dev (choose on it) or held_out (confirm on it).")]
ProtocolArg = Annotated[dict[str, Any] | None, Field(
    description="Optimiser protocol {protocol, restarts, seed, max_iter}; omit for the default (protocol 2: "
                "optimised in single precision, values re-run in double; protocol 1 is double throughout). "
                "Only evaluations with the same protocol compare.")]


@registry.tool(description="The circuit-recipe language: its grammar (steps, angles, the {l} {e} {v} placeholders, "
                         "w for edge weights) with worked examples, and its JSON schema. Read it before writing a "
                         "recipe.")
@_user_errors
def recipe_help() -> dict:
    root = Path(__file__).parents[1]  # the qtless package: recipes.md and schemas/ live there
    return {"grammar": (root / "recipes.md").read_text(encoding="utf-8"),
            "schema": json.loads((root / "schemas" / "recipe-1.json").read_text(encoding="utf-8"))}


def _short_eval(e: dict) -> dict:
    return {"id": e["id"], "status": e["status"], "cached": e.get("cached", False), "split": e["split"],
            "p": e["p"], "summary": e["summary"], "seconds": e["seconds"]}


@registry.tool(description="Check a circuit recipe without running it: its canonical form, id, parameter names, "
                         "and the circuit it builds on an example graph (a ring of 6 unless graph is given).")
@_user_errors
def recipe_validate(recipe: RecipeArg,
                    graph: Annotated[dict[str, Any] | None, Field(
                        description="{\"n\", \"edges\": [[a, b], ...], \"weights\"?}; default a ring of 6.")] = None,
                    p: Annotated[int, Field(description="Layers.")] = 1) -> dict:
    canon = validate_recipe(recipe)
    g = graph if graph is not None else {"n": 6, "edges": [[i, (i + 1) % 6] for i in range(6)]}
    c = build_recipe(canon, g, p)
    out = {"id": recipe_id(canon), "canonical": canon, "parameters": c.parameters,
           "graph": "ring of 6" if graph is None else "given",
           "circuit": {"num_qubits": c.num_qubits, "num_ops": len(c.ops), "depth": c.depth(),
                       "two_qubit_gates": sum(len(o.qubits) >= 2 for o in c.ops)},
           "encodes_assignment": encodes_assignment(canon, p)}
    if out["encodes_assignment"]:
        out["warning"] = (f"at p {p} the node steps alone can put each qubit into |0> or |1>, so the optimiser "
                          "can store the best cut in the parameters and score a ratio of 1 without the edge "
                          "steps; candidate_decide will suggest discard, and such a recipe should never be kept")
    return out


@registry.tool(description="Freeze a suite of MaxCut instances from a spec {\"suite\": 1, \"name\", \"graphs\": "
                         "{\"kind\": random_regular | erdos_renyi | ring | line | edges, \"n\": [sizes], ...}, "
                         "\"weights\"?, \"held_out\"?}. The same name and spec give the stored suite back.")
@_user_errors
def suite_create(spec: dict[str, Any]) -> dict:
    with Store() as s:
        got = suites.create(s, spec)
    xs = got["instances"]
    return {"name": got["name"], "id": got["id"], "instances": len(xs),
            "held_out": sum(x["split"] == "held_out" for x in xs), "sizes": sorted({x["n"] for x in xs})}


@registry.tool(description="List the suites: stored ones and the built-in 3reg-small and 3reg-medium.")
@_user_errors
def suite_list() -> dict:
    with Store() as s:
        have = s.suites()
    names = {x["name"] for x in have}
    return {"suites": have + [{"name": n, "built_in": True, "note": "created on first use", "spec": spec}
                              for n, spec in suites.BUILTIN.items() if n not in names]}


@registry.tool(description="Show a suite: its spec and each instance's size, edge count, optimum cut and split.")
@_user_errors
def suite_get(name: SuiteArg) -> dict:
    with Store() as s:
        got = suites.get(s, name)
    return {"name": got["name"], "id": got["id"], "spec": got["spec"],
            "instances": [{"idx": x["idx"], "n": x["n"], "edges": len(x["edges"]), "optimum": x["optimum"],
                           "split": x["split"]} for x in got["instances"]]}


def _candidate_out(c: dict) -> dict:
    return {k: v for k, v in c.items() if k != "id"}


@registry.tool(description="Enter a recipe in a project as a named candidate, with the candidate it varies (parent) "
                         "and why it might do better (rationale). Returns it with the JSON paths that differ from "
                         "its parent.")
@_user_errors
def candidate_add(project: str, name: str,
                  recipe: RecipeArg,
                  rationale: Annotated[str, Field(description="Why this variant might beat its parent.")],
                  parent: Annotated[str | None, Field(description="An earlier candidate's name.")] = None,
                  author: Annotated[str, Field(description="ai or human.")] = "ai") -> dict:
    with Store() as s:
        return _candidate_out(search.add_candidate(s, project, name, recipe, rationale, parent=parent,
                                                   author=author, search_run=search_run.get()))


@registry.tool(description="Score a candidate on a suite split at p layers (a job: each instance is optimised from "
                         "the protocol's seeded starts), then the reference QAOA in the same setting, and compare "
                         "them instance by instance (mean d, its standard error, wins/ties/losses). A stored "
                         "evaluation is returned at once; a stopped one resumes. Ratios are 'at least' values.")
@_user_errors
async def evaluate(project: str, candidate: str, suite: SuiteArg,
                   p: Annotated[int, Field(description="Layers.")], split: SplitArg = "dev",
                   protocol: ProtocolArg = None, device: DeviceArg = None,
                   timeout_s: TimeoutArg = 1800.0, ctx: Context | None = None) -> dict:
    from .. import evaluate as ev

    with Store() as s:
        c = search.candidate(s, project, candidate)
        ev.key(s, c["canonical"], suite, p, split, protocol)  # argument errors before the job starts
    dev = get_device(device)

    def work():
        with Store() as st:
            e = ev.evaluate(st, c["canonical"], suite, p, split, protocol, device=dev, progress=jobs.checkpoint)
            return e, ev.versus_reference(st, e, device=dev)

    try:
        e, vs = await _job(ctx, work, timeout_s)
    except jobs.TimedOut as t:
        raise Fail("timed_out", f"{t}; the finished instances are stored",
                   "call evaluate again with the same arguments to resume, with a larger timeout_s") from None
    same = c["recipe"] != search.REFERENCE and search.equivalent(vs["comparison"])
    return {"candidate": candidate, "evaluation": _short_eval(e), "reference": _short_eval(vs["reference"]),
            "comparison": vs["comparison"], "equivalent_to_reference": same,
            **({"note": search.EQUIVALENT + "; discard it or change it, a held_out run will not differ"}
               if same else {}), "exactness": ev.EXACTNESS}


@registry.tool(description="The ranked table of a project's candidates in one setting (suite, split, p, protocol): "
                         "mean and worst ratio, paired difference from the reference QAOA with its standard error, "
                         "wins/ties/losses, parameters, two-qubit gates, status. A row marked not_distinguishable "
                         "is within two standard errors of the row above.")
@_user_errors
def leaderboard(project: str, suite: SuiteArg, p: Annotated[int, Field(description="Layers.")],
                split: SplitArg = "dev", protocol: ProtocolArg = None) -> dict:
    with Store() as s:
        return search.leaderboard(s, project, suite, p, split, protocol)


@registry.tool(description="Record a keep or discard decision on a candidate, with the reason and the evaluation "
                         "ids it rests on (the candidate's, and its reference's if you like). Returns the verdict the "
                         "evidence suggests (keep: better than the "
                         "reference on dev by more than 2 SE and better on held_out; discard: worse, or level but "
                         "costlier; else undecided with the evaluation that would settle it). Deciding against "
                         "the suggestion is allowed; both are stored.")
@_user_errors
def candidate_decide(project: str, candidate: str,
                     verdict: Annotated[str, Field(description="keep or discard.")],
                     reason: str, evidence: Annotated[list[str], Field(description="Evaluation ids.")],
                     author: Annotated[str, Field(description="ai or human.")] = "ai") -> dict:
    with Store() as s:
        return search.decide(s, project, candidate, verdict, reason, evidence, author=author,
                             search_run=search_run.get())


# -- search runs ---------
SEARCH_GOAL = "find a recipe that beats QAOA on MaxCut at the same depth"
_RUN_HINT = "search_status lists the runs with their ids and status"


def _fail_from(e: Exception) -> Fail:
    """An ai.toml error ("[code] message\nNext: step") as a Fail with that code."""
    code, msg, nxt = parse_error(str(e))
    return Fail(code or "config", msg, nxt or "check ~/.config/qtless/ai.toml (AI > Settings)")


def _search_run(s, run: str) -> dict:
    try:
        return s.search_run(run)
    except KeyError:
        raise search.SearchError("run", f"there is no search run {run!r}", _RUN_HINT) from None


@registry.tool(description="Start an autonomous search run on a project: the AI proposes recipe variants, "
                         "evaluates them on the suite's dev split, confirms on held_out and decides, round after "
                         "round, until a cap, the stall rule (stall_rounds rounds in a row without a new keep) or "
                         "a stop. It spends real money (up to max_dollars). The run is queued here and runs in "
                         "qtless-server; follow it with search_status, end it with search_stop, and have the person "
                         "review its decisions with search_review. One queued or running run per project.")
@_user_errors
def search_start(project: str, goal: str = SEARCH_GOAL,
                 suite: SuiteArg = "3reg-small", p: int = 1,
                 max_dollars: Annotated[float, Field(description="Dollar cap for the whole run.")] = 2.0,
                 max_hours: Annotated[float, Field(description="Time cap in hours, from the start.")] = 2.0,
                 max_rounds: int = 10, stall_rounds: int = 3,
                 model: Annotated[str | None, Field(description="provider:model; omit for the ai.toml default.")]
                 = None,
                 effort: Annotated[str | None, Field(description="low, medium, high, xhigh or max; omit for the "
                                                     "ai.toml effort.")] = None) -> dict:
    from .. import evaluate, tools  # the package: qtless-server sets tools.WORKER_HERE when the worker runs there
    from ..ai.config import EFFORTS, ConfigError, key_status, load_config
    from ..ai.spend import price
    from ..ai.verified import is_verified

    for name, v in (("p", p), ("max_rounds", max_rounds), ("stall_rounds", stall_rounds)):
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise search.SearchError(name, f"{name} is a whole number of at least 1, not {v!r}")
    for name, v in (("max_dollars", max_dollars), ("max_hours", max_hours)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < float("inf"):
            raise search.SearchError(name, f"{name} must be a finite number more than 0, not {v!r}")
    if not isinstance(goal, str) or not goal.strip():
        raise search.SearchError("goal", "a run needs a goal")
    if not isinstance(project, str) or not project.strip():
        raise search.SearchError("project", "a run needs a project name")
    if effort is not None and effort not in EFFORTS:
        raise search.SearchError("effort", f"effort is one of {', '.join(EFFORTS)}, not {effort!r}")
    try:
        cfg = load_config()
        provider, model_id = cfg.model_for(model)
    except ConfigError as e:
        raise _fail_from(e) from None
    if price(model_id, {"input_tokens": 1}, cfg.prices) is None:
        raise Fail("price", f"no known price for {model_id}, so the run's dollar cap cannot hold",
                   "add it under [prices] in ai.toml, or start the run with a priced model")
    if tools.WORKER_HERE and not os.environ.get("QTLESS_AI_FAKE"):  # a scripted provider needs no key
        key = key_status(provider)
        if not key["found"]:
            raise Fail("no_key", f"no API key for provider {provider.name}, so the run would fail in the worker", key["how"])
    if tools.WORKER_HERE and not is_verified(provider):  # a scripted provider too: set-up is what the pane gates on
        raise Fail("not_set_up", f"provider {provider.name} has not passed Test with its current settings and key",
                   "open AI → Settings and press Test")
    with Store() as s:
        suites.get(s, suite)
        created = s.ensure_project(project)
        try:
            rid = s.add_search_run(project, goal=goal.strip(), suite=suite, p=p,
                                   protocol_id=evaluate.protocol_id(None), model=f"{provider.name}:{model_id}",
                                   effort=effort or cfg.effort, max_dollars=float(max_dollars), max_hours=float(max_hours),
                                   max_rounds=max_rounds, stall_rounds=stall_rounds)
        except ValueError as e:
            raise search.SearchError("project", f"{e}; a project has one queued or running run at a time",
                                     "wait for it, or end it with search_stop") from None
        note = "queued; the run worker in qtless-server (the qtless-web service) starts it"
        if not tools.WORKER_HERE:
            note += "; the API key is checked only when the worker starts the run, so a missing key shows up in search_status"
        return s.search_run(rid) | {"project_created": created, "note": note}


def _caps_left(s, run: dict) -> dict:
    from datetime import datetime, timezone

    spent = s.chat_spend(f"search-{run['id']}-")  # also for an ended run: a failure fallback leaves `spend` at 0
    hours = run["max_hours"]
    if run["started_at"]:
        end = datetime.fromisoformat(run["ended_at"]) if run["ended_at"] else datetime.now(timezone.utc)
        hours -= (end - datetime.fromisoformat(run["started_at"])).total_seconds() / 3600
    return {"dollars": round(max(0.0, run["max_dollars"] - spent), 4), "hours": round(max(0.0, hours), 3),
            "rounds": max(0, run["max_rounds"] - run["rounds"])}


def _ranked(s, run: dict) -> dict:
    out = {}
    for split in ("dev", "held_out"):
        try:
            out[split] = search.leaderboard(s, run["project"], run["suite"], run["p"], split,
                                            protocol_id=run["protocol_id"])
        except (ValueError, KeyError) as e:
            out[split] = {"rows": [], "note": str(e)}
    return out


@registry.tool(description="A search run's state: status, rounds, spend, caps left (dollars, hours, rounds), its "
                         "round notes, the ranked tables of its setting (dev and held_out), the stop reason and "
                         "final report, and how many of its decisions wait for the person's review. Give run, or "
                         "project for its newest run; neither lists every run.")
@_user_errors
def search_status(run: str | None = None, project: str | None = None) -> dict:
    with Store() as s:
        if run is None and project is None:
            return {"runs": [{k: r[k] for k in ("id", "project", "status", "rounds", "spend", "created_at")}
                             | {"to_review": s.to_review(r["id"])} for r in s.search_runs()]}
        if run is None:
            runs = s.search_runs(project)
            if not runs:
                raise search.SearchError("project", f"project {project!r} has no search runs",
                                         "start one with search_start")
            run = runs[0]["id"]
        r = _search_run(s, run)
        if project is not None and r["project"] != project:
            raise search.SearchError("project", f"search run {run} belongs to project {r['project']!r}, not {project!r}",
                                     "leave out project, or pass the run's own")
        n = s.to_review(r["id"])
        return r | {"caps_left": _caps_left(s, r), "ranked": _ranked(s, r), "to_review": n,
                    "review": f"{n} decisions to review" + (" (search_review lists them)" if n else "")}


@registry.tool(description="Stop a search run. A queued run ends at once; a running one is asked to stop and "
                         "ends at its next check (a running evaluation is cancelled and kept to resume), with a "
                         "final report. search_status shows when it has ended.")
@_user_errors
def search_stop(run: str) -> dict:
    from ..store import RUN_ENDED

    with Store() as s:
        for _ in range(2):  # a claim may win between the read and the stop: then ask the runner
            r = _search_run(s, run)
            if r["status"] in RUN_ENDED:
                raise search.SearchError("run", f"search run {run} already ended ({r['status']})", _RUN_HINT)
            if r["status"] == "running":
                s.update_search_run(run, stop_requested=True)
                return s.search_run(run)
            if s.stop_queued_run(run, "stopped before it started",
                                 "The run was stopped before it started; nothing was spent."):
                return s.search_run(run)
        raise search.SearchError("run", f"search run {run} changed status twice meanwhile; try again", _RUN_HINT)


def _run_decisions(s, run: dict) -> list[dict]:
    """The run's decisions, newest first, each with its candidate, parent and recipe diff."""
    out = []
    for c in search.candidates(s, run["project"]):
        for d in c["decisions"]:
            if d["search_run"] == run["id"]:
                out.append({"id": d["id"], "candidate": c["name"], "parent": c["parent"], "diff": c["diff"],
                            "rationale": c["rationale"], "verdict": d["verdict"], "reason": d["reason"],
                            "suggested": d["suggested"], "evidence": d["evidence"], "author": d["author"],
                            "created_at": d["created_at"],
                            "reviewed": d["reviewed_at"] and {"by": d["reviewed_by"], "at": d["reviewed_at"]},
                            "to_review": d["author"] == "ai" and not d["reviewed_at"] and d is c["decisions"][-1]})
    return sorted(out, key=lambda d: -d["id"])


@registry.tool(description="Review a search run's decisions. Without action: its decisions, newest first, each "
                         "with the candidate, its parent and recipe diff, the verdict, reason, suggested verdict, "
                         "evidence (evaluation ids) and review state. action 'accept' marks an agent decision "
                         "reviewed; 'overturn' records the person's opposite decision with their reason and marks "
                         "the agent's reviewed. Accept or overturn only on the person's word: they are the review. The review "
                         "stamp names the channel it came through (ide, mcp or chat).")
@_user_errors
def search_review(run: str, decision: int | None = None,
                  action: Annotated[str | None, Field(description="accept or overturn; omit to list.")] = None,
                  reason: Annotated[str | None, Field(description="Why, for an overturn.")] = None) -> dict:
    with Store() as s:
        r = _search_run(s, run)
        if action is None:
            return {"run": run, "decisions": _run_decisions(s, r), "to_review": s.to_review(run)}
        if action not in ("accept", "overturn"):
            raise search.SearchError("action", f"action is accept or overturn, not {action!r}")
        mine = {d["id"]: d for d in _run_decisions(s, r) if d["author"] == "ai"}
        if decision not in mine:
            raise search.SearchError("decision", f"{decision!r} is not an agent decision of search run {run}",
                                     "search_review with the run alone lists its decisions and their ids")
        try:
            if action == "accept":
                s.review_decision(decision, review_channel.get())
                out = {}
            else:
                out = search.overturn(s, r["project"], decision, reason or "", reviewed_by=review_channel.get())
        except search.SearchError:
            raise
        except ValueError as e:  # already reviewed
            raise search.SearchError("decision", str(e), "search_review lists each decision's review state") from None
        now = {d["id"]: d for d in _run_decisions(s, r)}
        shown = now[out["decision"]["id"]] if out else now[decision]
        return {"decision": shown, "to_review": s.to_review(run)} | ({"suggested": out["suggested"]} if out else {})
