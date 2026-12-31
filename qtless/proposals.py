"""Notebook proposals: the web-only tools a chat in the IDE offers on top of the qtless tools.

A message from the IDE carries a snapshot of the open notebook; the turn keeps it, and
  notebook_read {ids?}            answers from it: the cells in full (source, settings, output);
  notebook_propose {ops, run, note} checks the ops against it and returns at once with a proposal id.
The page draws the proposal as diffs on the cells; the person applies or rejects it (or the chat
applies it by itself when Auto-apply is on and nothing is deleted), the page runs the listed cells,
and the next message reports what happened (`with_reports`). The model never writes into the
notebook itself.

An op is one of
  {op: "insert", id?, after?, kind, source? | circuit?, observable?, ...}  a new cell; `after` is a
      cell id (or "start"; the end when left out); `id` names it for later ops and `run`
  {op: "edit", id, source? | params? | settings...}  new source (markdown, circuit), symbol values
      (circuit) or settings (run, sweep)
  {op: "delete", id}
Run settings: circuit (a circuit cell id), observable, shots, noise, method; sweep settings:
circuit, observable, param, start, stop, points. A circuit's symbols take the values on its cell
(`params`): run cells use them, a sweep varies its param and keeps the others.
"""
from __future__ import annotations

import json
import math
import re
import uuid

from . import qasm
from .errors import format_error
from .notebook import KINDS
from .tools import METHODS, ToolResult, ToolSpec

MAX_OPS = 40
MAX_RUN = 20
READ_MAX_CHARS = 30_000
ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
FIELDS = {"run": ("circuit", "observable", "shots", "noise", "method"),
          "sweep": ("circuit", "observable", "param", "start", "stop", "points")}


def _kind(cell: dict) -> str:
    q = cell.get("qtless") if isinstance(cell.get("qtless"), dict) else {}
    return q.get("kind") or ("markdown" if cell.get("type") == "markdown" else "other")


def _num(v, what: str, lo: float | None = None, hi: float | None = None, integer: bool = False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (integer and int(v) != v):
        raise ValueError(f"{what} must be {'an integer' if integer else 'a number'}")
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        raise ValueError(f"{what} must be between {lo} and {hi}")
    return int(v) if integer else float(v)


def _settings(kind: str, op: dict, cells: list[tuple[str, str]], fill: bool) -> dict:
    """A run or sweep cell's settings from an op, checked; with `fill`, the defaults a new cell takes."""
    unknown = [k for k in op if k not in FIELDS[kind] + ("op", "id", "after", "kind")]
    if "params" in unknown:
        c = op.get("circuit") if isinstance(op.get("circuit"), str) else "<its circuit>"
        keeps = "; the sweep varies its param and keeps the others" if kind == "sweep" else ""
        raise ValueError(f"a {kind} cell takes no params: it uses the symbol values on its circuit cell{keeps}; "
                         f"set them with {{op: 'edit', id: '{c}', params: {{name: value}}}}")
    if unknown:
        raise ValueError(f"a {kind} cell has no setting {unknown[0]!r}; use {', '.join(FIELDS[kind])}")
    out = {}
    if "circuit" in op or fill:
        c = op.get("circuit")
        if not isinstance(c, str) or (c, "circuit") not in cells:
            raise ValueError(f"circuit must name a circuit cell (by id); {c!r} is not one")
        out["circuit"] = c
    if "observable" in op or fill:
        if not isinstance(op.get("observable", ""), str):
            raise ValueError("observable must be a string such as \"Z0 Z1\"")
        out["observable"] = op.get("observable", "").strip()
    if kind == "run":
        if op.get("shots") is not None:
            out["shots"] = _num(op["shots"], "shots", 1, 10_000_000, integer=True)
        elif "shots" in op or fill:
            out["shots"] = None
        if op.get("noise") is not None:
            out["noise"] = _num(op["noise"], "noise", 0, 1)
        elif "noise" in op or fill:
            out["noise"] = None
        if "method" in op or fill:
            m = op.get("method") or "auto"
            if m not in METHODS:
                raise ValueError(f"method must be one of {', '.join(METHODS)}")
            out["method"] = m
        if fill and not out["observable"] and not out["shots"]:
            raise ValueError("a run cell needs an observable, shots, or both")
        return out
    if "param" in op or fill:
        if not isinstance(op.get("param"), str) or not op.get("param"):
            raise ValueError("param must name the circuit parameter to sweep")
        out["param"] = op["param"]
    for k, default in (("start", 0.0), ("stop", 3.141592653589793)):
        if k in op:
            out[k] = _num(op[k], k)
        elif fill:
            out[k] = default
    if "points" in op:
        out["points"] = _num(op["points"], "points", 2, 401, integer=True)
    elif fill:
        out["points"] = 21
    if fill and not out["observable"]:
        raise ValueError("a sweep needs an observable")
    return out


def _params(values, source: str) -> dict:
    """Symbol values for a circuit cell, checked against the symbols its source uses."""
    if not isinstance(values, dict) or not values:
        raise ValueError("params must be an object of symbol values such as {\"gamma\": 0.4}")
    try:
        names = qasm.parse(source).parameters
    except Exception:  # noqa: BLE001 -- a circuit that does not parse has no symbols to set
        names = []
    out = {}
    for k, v in values.items():
        if k not in names:
            has = f"its symbols are {', '.join(names)}" if names else "it has none"
            raise ValueError(f"params: the circuit has no symbol {k!r}; {has}")
        out[k] = _num(v, f"params.{k}")
        if not math.isfinite(out[k]):
            raise ValueError(f"params.{k} must be a finite number")
    return out


def _source(kind: str, op: dict) -> str:
    src = op.get("source")
    if not isinstance(src, str):
        raise ValueError(f"a {kind} cell needs its source as a string")
    if kind == "circuit":
        try:
            qasm.parse(src)
        except Exception as e:  # noqa: BLE001 -- the parser's message is what the model needs
            raise ValueError(f"the circuit does not parse: {e}") from None
    return src


def check_proposal(snapshot: dict | None, args: dict) -> dict:
    """The proposal's ops, run list and note, checked against the notebook snapshot and filled in
    with defaults; ValueError says which op is wrong and why."""
    if not snapshot:
        raise ValueError("no notebook is open in the IDE; notebook tools work only from the IDE's AI pane")
    ops, run, note = args.get("ops"), args.get("run") or [], args.get("note") or ""
    if not isinstance(ops, list) or not ops:
        raise ValueError("ops must be a non-empty list")
    if len(ops) > MAX_OPS:
        raise ValueError(f"at most {MAX_OPS} ops in one proposal")
    if not isinstance(run, list) or len(run) > MAX_RUN or not all(isinstance(r, str) for r in run):
        raise ValueError(f"run must be a list of at most {MAX_RUN} cell ids")
    if not isinstance(note, str):
        raise ValueError("note must be a string")
    cells = [(c.get("id"), _kind(c)) for c in snapshot.get("cells") or [] if isinstance(c, dict)]
    uses = {c.get("id"): (c.get("qtless") or {}).get("circuit") for c in snapshot.get("cells") or []
            if isinstance(c, dict) and isinstance(c.get("qtless"), dict)}
    sources = {c.get("id"): str(c.get("source") or "") for c in snapshot.get("cells") or [] if isinstance(c, dict)}
    out, fresh = [], 0
    for n, op in enumerate(ops, 1):
        try:
            if not isinstance(op, dict):
                raise ValueError("each op must be an object")
            what = op.get("op")
            ids = [i for i, _ in cells]
            if what == "insert":
                kind = op.get("kind")
                if kind not in KINDS:
                    raise ValueError(f"kind must be one of {', '.join(KINDS)}")
                cid = op.get("id")
                if cid is None:
                    fresh += 1
                    while f"new{fresh}" in ids:
                        fresh += 1
                    cid = f"new{fresh}"
                if not isinstance(cid, str) or not ID.match(cid):
                    raise ValueError("id must be 1 to 32 letters, digits, '-' or '_'")
                if cid in ids:
                    raise ValueError(f"cell id {cid!r} is already taken")
                after = op.get("after")
                if after is not None and after != "start" and after not in ids:
                    raise ValueError(f"after: no cell {after!r}")
                at = len(cells) if after is None else 0 if after == "start" else ids.index(after) + 1
                new = {"op": "insert", "id": cid, "after": after, "kind": kind}
                if kind in FIELDS:
                    new.update(_settings(kind, op, cells[:at], fill=True))
                    uses[cid] = new["circuit"]
                else:
                    takes = ("source", "params") if kind == "circuit" else ("source",)
                    extra = [k for k in op if k not in ("op", "id", "after", "kind") + takes]
                    if extra:
                        raise ValueError(f"a {kind} cell takes only {' and '.join(takes)}; not {extra[0]!r}")
                    new["source"] = sources[cid] = _source(kind, op)
                    if "params" in op:
                        new["params"] = _params(op["params"], new["source"])
                cells.insert(at, (cid, kind))
                out.append(new)
            elif what == "edit":
                cid = op.get("id")
                if cid not in ids:
                    raise ValueError(f"no cell {cid!r}")
                kind = cells[ids.index(cid)][1]
                new = {"op": "edit", "id": cid}
                if kind in FIELDS:
                    s = _settings(kind, {k: v for k, v in op.items() if k not in ("op", "id")}, cells, fill=False)
                    if "circuit" in s and ids.index(s["circuit"]) > ids.index(cid):
                        raise ValueError(f"circuit {s['circuit']!r} comes after the cell; a cell uses a circuit above it")
                    if not s:
                        raise ValueError("an edit needs at least one setting to change")
                    new.update(s)
                    uses[cid] = s.get("circuit", uses.get(cid))
                elif kind in ("markdown", "circuit"):
                    takes = ("source", "params") if kind == "circuit" else ("source",)
                    extra = [k for k in op if k not in ("op", "id") + takes and not (k == "kind" and op[k] == kind)]
                    if extra:
                        raise ValueError(f"a {kind} cell edit takes only {' and '.join(takes)}; not {extra[0]!r}")
                    if "source" in op or "params" not in op:
                        new["source"] = sources[cid] = _source(kind, op)
                    if "params" in op:
                        new["params"] = _params(op["params"], sources.get(cid, ""))
                else:
                    raise ValueError(f"cell {cid!r} cannot be edited here")
                out.append(new)
            elif what == "delete":
                cid = op.get("id")
                if cid not in ids:
                    raise ValueError(f"no cell {cid!r}")
                users = [u for u, c in uses.items() if c == cid and u in ids and u != cid]
                if users:
                    raise ValueError(f"cell {users[0]!r} uses this circuit; delete or edit it first")
                del cells[ids.index(cid)]
                out.append({"op": "delete", "id": cid})
            else:
                raise ValueError("op must be insert, edit or delete")
        except ValueError as e:
            raise ValueError(f"op {n}: {e}") from None
    kinds = dict(cells)
    for r in run:
        if kinds.get(r) not in ("run", "sweep"):
            raise ValueError(f"run: {r!r} is not a run or sweep cell after the ops")
    return {"ops": out, "run": list(dict.fromkeys(run)), "note": note.strip()}


def read_cells(snapshot: dict | None, ids: list | None) -> dict:
    """The cells (all, or those named) in full, as the snapshot holds them."""
    if not snapshot:
        raise ValueError("no notebook is open in the IDE; notebook tools work only from the IDE's AI pane")
    cells = [c for c in snapshot.get("cells") or [] if isinstance(c, dict)]
    if ids is not None:
        if not isinstance(ids, list):
            raise ValueError("ids must be a list of cell ids")
        known = {c.get("id") for c in cells}
        missing = [i for i in ids if i not in known]
        if missing:
            raise ValueError(f"no cell {missing[0]!r}")
        cells = [c for c in cells if c.get("id") in ids]
    out, size = [], 0
    for i, c in enumerate(snapshot.get("cells") or []):
        if c not in cells:
            continue
        item = {"n": i + 1, "id": c.get("id"), "kind": _kind(c), "source": c.get("source"),
                "settings": {k: v for k, v in (c.get("qtless") or {}).items() if k not in ("kind", "output")},
                "output": (c.get("qtless") or {}).get("output"), "stale": bool(c.get("stale")), "error": c.get("error")}
        size += len(json.dumps(item, default=str))
        if size > READ_MAX_CHARS and out:
            return {"cells": out, "cut": f"{len(cells) - len(out)} more cells left out; read them by id"}
        out.append(item)
    return {"cells": out}


PROPOSE_DESCRIPTION = (
    "Propose changes to the person's open notebook (IDE only). The page shows them as diffs on the cells; "
    "the person applies or rejects them (or the chat's Auto-apply applies them at once; the result's status "
    "says which), the page runs the cells in `run`, and the next message tells you what happened. "
    "Returns at once with a proposal id; do not wait for it or call it again for the same change. "
    "ops, in order: {op:'insert', id?, after?, kind, ...} where kind is markdown or circuit (with source: QASM "
    "for a circuit, and params?: {symbol: value}) or run (circuit: a circuit cell id, observable, "
    "shots?, noise?, method?) or sweep (circuit, "
    "observable, param, start, stop, points); after is a cell id or 'start' (the end if left out); give id to "
    "refer to the new cell in later ops and in run. {op:'edit', id, source} for markdown and circuit cells, "
    "{op:'edit', id, params} sets a circuit's symbol values, {op:'edit', id, <settings>} for run and sweep "
    "cells. {op:'delete', id}. A circuit's symbols (rx(theta)) take the values on its cell, 0.5 until set: run "
    "cells use them (a run cell takes no params), a sweep varies its param and keeps the others. Cell ids are the #ids in the "
    "<notebook> outline. run: run or sweep cell ids to run after applying. note: one line for the person.")
PROPOSE_SCHEMA = {
    "type": "object",
    "properties": {
        "ops": {"type": "array", "items": {"type": "object", "properties": {
            "op": {"type": "string", "enum": ["insert", "edit", "delete"]},
            "id": {"type": "string"}, "after": {"type": "string"},
            "kind": {"type": "string", "enum": list(KINDS)}, "source": {"type": "string"},
            "params": {"type": "object", "additionalProperties": {"type": "number"}},
            "circuit": {"type": "string"}, "observable": {"type": "string"},
            "shots": {"type": "integer"}, "noise": {"type": "number"},
            "method": {"type": "string", "enum": list(METHODS)},
            "param": {"type": "string"}, "start": {"type": "number"}, "stop": {"type": "number"},
            "points": {"type": "integer"}}, "required": ["op"]}},
        "run": {"type": "array", "items": {"type": "string"}},
        "note": {"type": "string"},
    },
    "required": ["ops"],
}
READ_DESCRIPTION = ("Read cells of the person's open notebook in full (IDE only): source, settings, output. "
                    "ids: cell ids from the <notebook> outline; all cells when left out.")
READ_SCHEMA = {"type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"}}}}


class NotebookTools:
    """The qtless tools plus notebook_read and notebook_propose, answering from this turn's
    snapshot; `proposed` collects this turn's proposals by id."""

    def __init__(self, base, snapshot: dict):
        self.base, self.snapshot, self.proposed = base, snapshot, {}

    def specs(self) -> list[ToolSpec]:
        return self.base.specs() + [ToolSpec("notebook_read", READ_DESCRIPTION, None, READ_SCHEMA),
                                    ToolSpec("notebook_propose", PROPOSE_DESCRIPTION, None, PROPOSE_SCHEMA)]

    async def call(self, name: str, arguments: dict, progress=None) -> ToolResult:
        try:
            if name == "notebook_read":
                return ToolResult(True, data=read_cells(self.snapshot, arguments.get("ids")))
            if name == "notebook_propose":
                p = check_proposal(self.snapshot, arguments)
                pid = "p" + uuid.uuid4().hex[:6]
                self.proposed[pid] = p
                return ToolResult(True, data={"proposal": pid, **p, **_fate(self.snapshot, p)})
        except ValueError as e:
            return ToolResult(False, error=format_error("invalid_proposal", str(e), "fix the ops and propose again"))
        return await self.base.call(name, arguments, progress=progress)


def _fate(snapshot: dict, p: dict) -> dict:
    """What happens to a proposal: the page applies it at once when this chat's Auto-apply
    is on, except one that deletes a cell; otherwise it waits for the person."""
    if snapshot.get("auto_apply") is True:
        if not any(op["op"] == "delete" for op in p["ops"]):
            return {"status": "applied now (Auto-apply is on)",
                    "next": "The page applies it now and runs the cells in run; do not ask the person to apply "
                            "it. The next message reports how the runs went."}
        return {"status": "waiting for the person (it deletes a cell, which Auto-apply never does)",
                "next": "Nothing changes until the person applies or rejects it; the next message says which."}
    return {"status": "waiting for the person (Auto-apply is off)",
            "next": "Nothing changes until the person applies or rejects it; the next message says which and "
                    "how the runs went."}


def with_reports(message: str, reports) -> str:
    """The message with what the person did with earlier proposals in front of it:
    reports are [{proposal, status: applied|rejected, ran: [{id, ok, error?}]}] from the page."""
    lines = []
    for r in reports if isinstance(reports, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("proposal"), str):
            continue
        status = r.get("status") if r.get("status") in ("applied", "rejected", "auto-applied") else "unknown"
        line = f"[Proposal {r['proposal'][:16]}: {status}"
        ran = [x for x in r.get("ran") or [] if isinstance(x, dict)]
        if ran:
            line += "; ran " + ", ".join(
                f"#{str(x.get('id'))[:32]} " + ("ok" if x.get("ok") else f"failed: {str(x.get('error') or '?')[:200]}")
                for x in ran[:MAX_RUN])
        lines.append(line + ".]")
    return "\n".join(lines + [message]) if lines else message
