"""qtless notebooks: nbformat 4.5 `.ipynb` files with qtless data in `metadata.qtless`.

Markdown cells are nbformat markdown cells. Circuit, run and sweep cells are raw cells whose
`metadata.qtless.kind` says which; a circuit cell's source is its QASM, a run or sweep cell's
source is a one-line summary regenerated on write. The IDE (`web/ide/notebook.js`) writes the
same bytes as `dumps`: sorted keys, one-space indent, sources as lists of lines, a final newline.
"""
from __future__ import annotations

import json
import re
import secrets

KINDS = ("markdown", "circuit", "run", "sweep")
VERSION = 1
_ID = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class NotebookError(ValueError):
    pass


def new_id() -> str:
    return secrets.token_hex(4)


def _lines(text: str) -> list[str]:
    """nbformat's multiline string: the text split after each "\\n" only (not splitlines(), which
    also splits at \\r, \\f, U+2028 and others; the IDE splits the same way)."""
    return re.findall(r"[^\n]*\n|[^\n]+$", text)


def _text(source) -> str:
    return "".join(source) if isinstance(source, list) else str(source or "")


def summary(meta: dict) -> str:
    """The readable one-line source of a run or sweep cell."""
    kind = meta.get("kind")
    target = f"circuit {meta['circuit']}" if meta.get("circuit") else "circuit above"
    if kind == "run":
        what = [f"<{meta['observable']}>" if meta.get("observable") else None,
                f"{meta['shots']} shots" if meta.get("shots") else None]
        how = f"method {meta.get('method') or 'auto'}"
        return f"run {', '.join(w for w in what if w) or '(nothing to measure)'} on {target}; {how}"
    if kind == "sweep":
        obs = f"<{meta['observable']}>" if meta.get("observable") else "(no observable)"
        return (f"sweep {obs} over {meta.get('param') or '?'} from {meta.get('start')} to "
                f"{meta.get('stop')} in {meta.get('points')} points on {target}")
    return ""


def markdown_cell(text: str, id: str | None = None) -> dict:
    return {"cell_type": "markdown", "id": id or new_id(), "metadata": {}, "source": text}


def circuit_cell(qasm: str, params: dict | None = None, id: str | None = None) -> dict:
    meta = {"kind": "circuit", "lang": "qasm", "params": dict(params or {})}
    return {"cell_type": "raw", "id": id or new_id(), "metadata": {"qtless": meta}, "source": qasm}


def run_cell(id: str | None = None, **settings) -> dict:
    meta = {"kind": "run", "circuit": None, "observable": "", "shots": None, "noise": None,
            "method": "auto", "accuracy": None, **settings}
    return {"cell_type": "raw", "id": id or new_id(), "metadata": {"qtless": meta}, "source": summary(meta)}


def sweep_cell(id: str | None = None, **settings) -> dict:
    meta = {"kind": "sweep", "circuit": None, "observable": "", "param": None, "start": 0,
            "stop": 3.141592653589793, "points": 21, **settings}
    return {"cell_type": "raw", "id": id or new_id(), "metadata": {"qtless": meta}, "source": summary(meta)}


def new_notebook(cells: list[dict] | None = None, project: str | None = None) -> dict:
    return {"cells": list(cells or []), "metadata": {"qtless": {"version": VERSION, "project": project}},
            "nbformat": 4, "nbformat_minor": 5}


def kind(cell: dict) -> str:
    """markdown, circuit, run or sweep; any other cell (code, plain raw) is 'other'."""
    if cell.get("cell_type") == "markdown":
        return "markdown"
    k = (cell.get("metadata") or {}).get("qtless", {}).get("kind")
    return k if cell.get("cell_type") == "raw" and k in KINDS[1:] else "other"


def loads(text: str) -> dict:
    """Read a notebook. Sources become plain strings; cells without an id get one (files from
    nbformat < 4.5); a notebook without qtless metadata gets it. Raises NotebookError."""
    try:
        nb = json.loads(text)
    except json.JSONDecodeError as e:
        raise NotebookError(f"not JSON: {e}") from None
    if not isinstance(nb, dict) or nb.get("nbformat") != 4 or not isinstance(nb.get("cells"), list):
        raise NotebookError("not an nbformat 4 notebook")
    nb["nbformat_minor"] = max(int(nb.get("nbformat_minor") or 0), 5)
    meta = nb.setdefault("metadata", {})
    q = meta.setdefault("qtless", {})
    q.setdefault("version", VERSION)
    q.setdefault("project", None)
    seen = set()
    for cell in nb["cells"]:
        if not isinstance(cell, dict) or "cell_type" not in cell:
            raise NotebookError("a cell has no cell_type")
        cell["source"] = _text(cell.get("source"))
        cell.setdefault("metadata", {})
        if not _ID.match(str(cell.get("id") or "")) or cell["id"] in seen:
            cell["id"] = new_id()
        seen.add(cell["id"])
    return nb


def dumps(nb: dict) -> str:
    """Write a notebook the way the IDE does; run and sweep summaries are regenerated."""
    out = json.loads(json.dumps(nb))
    for cell in out["cells"]:
        if kind(cell) in ("run", "sweep"):
            cell["source"] = summary(cell["metadata"]["qtless"])
        cell["source"] = _lines(_text(cell.get("source")))
    return json.dumps(out, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
