"""The explorer's routes: stored runs as rows (/api/runs) and one run as what it ran and what came
out (/api/runs/get). Private: the store is this machine's."""
from __future__ import annotations

import json

from .route import ApiError, Route

RUNS_MAX = 500


def api_runs(body):
    """Stored runs, newest first, as summary rows; `project` keeps that project's runs only."""
    from ..store import Store

    with Store() as s:
        rows = s.runs()
        project = body.get("project")
        if project:
            try:
                keep = set(s.project(str(project))["runs"])
            except KeyError:
                raise ApiError(f"no project named {project!r}", 404) from None
            rows = [r for r in rows if r["id"] in keep]
        rows.reverse()
        limit = max(1, min(int(body.get("limit") or 200), RUNS_MAX))
        return {"runs": rows[:limit], "total": len(rows)}


def api_runs_get(body):
    """What a stored run ran and what came out, enough to rebuild it as notebook cells."""
    from .. import fmt
    from ..store import Store

    with Store() as s:
        try:
            rec = s.get_run(str(body.get("id", "")))
        except KeyError:
            raise ApiError(f"no run {body.get('id')!r}", 404) from None
        text = s.circuit_text(rec["circuit_hash"])
        args = json.loads(rec["params"])
        res = json.loads(rec["result"])
        return {"id": rec["id"], "created_at": rec["created_at"], "qasm": text, "observable": fmt.obs_text(rec["observable"]),
                "shots": rec["shots"], "params": args.get("binding") or {}, "options": args.get("options") or {},
                "method": rec["backend"], "expectation": res.get("expectation"),
                "exactness": json.loads(rec["exactness"]), "seconds": json.loads(rec["timings"]).get("seconds")}


ROUTES = {
    ("POST", "/api/runs"): Route(api_runs, private=True),
    ("POST", "/api/runs/get"): Route(api_runs_get, private=True),
}
