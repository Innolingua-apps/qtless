"""The notebook outline a chat message carries in the IDE.

The IDE's AI pane sends a snapshot of the open notebook with each message:
{path, sel, cells: [{id, type, source, qtless, stale, error}]}, where `qtless` is the cell's
metadata.qtless (kind, observable, output, ...) and `error` the circuit's parse error if any.
`notebook_outline` turns it into a compact text block for the model: one line per cell (kind,
first lines, output summary), the problems, and the selected cell in full (with the circuit a
run or sweep cell uses). Past `limit` characters the lines farthest from the selected cell go
first, then the full text is cut; the selected cell's line and its neighbours stay.
"""
from __future__ import annotations

OUTLINE_MAX_CHARS = 12_000
LINE_CHARS = 160  # a cell's line in the outline
FULL_CHARS = 6_000  # the selected cell (and its circuit) in full, at most


def _short(text: str, n: int = LINE_CHARS) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _num(v) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return str(v)
    return f"{v:.6g}"


def _exactness(e) -> str:
    if isinstance(e, dict):
        kind = e.get("kind", "?")
        if kind == "bounded" and e.get("bound") is not None:
            return f"bounded, |error| <= {_num(e['bound'])}"
        if kind == "estimated" and e.get("estimate") is not None:
            return f"estimated, error ~ {_num(e['estimate'])}"
        return str(kind)
    return str(e) if e else "?"


def _code_lines(src: str) -> list[str]:
    """A circuit's lines that say something: no header, includes, blanks or comments."""
    out = []
    for line in src.splitlines():
        s = line.strip()
        if not s or s.startswith("//") or s.startswith("OPENQASM") or s.startswith("include"):
            continue
        out.append(s)
    return out


def _output(q: dict, stale: bool) -> str:
    out = q.get("output")
    if not out:
        return "not run"
    if out.get("error"):
        return f"failed: {_short(str(out['error']), 100)}"
    mark = " (stale: inputs changed since)" if stale else ""
    if q.get("kind") == "sweep":
        x, y = out.get("x") or [], out.get("y") or []
        pts = [(a, b) for a, b in zip(x, y) if isinstance(b, (int, float))]
        if not pts:
            return "no values" + mark
        lo, hi = min(pts, key=lambda p: p[1]), max(pts, key=lambda p: p[1])
        p = out.get("param") or q.get("param") or "x"
        return (f"min {_num(lo[1])} at {p}={_num(lo[0])}, max {_num(hi[1])} at {p}={_num(hi[0])} "
                f"({_exactness(out.get('exactness'))}){mark}")
    parts = []
    if out.get("value") is not None:
        parts.append(f"= {_num(out['value'])} ({_exactness(out.get('exactness'))})")
    if out.get("shots"):
        parts.append(f"{out['shots']} shots")
    if out.get("method"):
        parts.append(f"by {out['method']}")
    return (", ".join(parts) or "ran") + mark


def _settings(q: dict) -> str:
    obs = f"<{q['observable']}>" if q.get("observable") else "(no observable)"
    if q.get("kind") == "sweep":
        return (f"{obs} over {q.get('param') or '?'} from {_num(q.get('start'))} to {_num(q.get('stop'))}, "
                f"{q.get('points')} points")
    extra = [f"{q['shots']} shots" if q.get("shots") else "", f"noise {q['noise']}" if q.get("noise") else "",
             f"method {q['method']}" if q.get("method") not in (None, "", "auto") else ""]
    return " ".join([obs] + [e for e in extra if e])


def _kind(c: dict) -> str:
    q = c.get("qtless") or {}
    return q.get("kind") or ("markdown" if c.get("type") == "markdown" else c.get("type") or "cell")


def _line(i: int, c: dict, index: dict) -> str:
    q, kind, src = c.get("qtless") or {}, _kind(c), str(c.get("source") or "")
    head = f"[{i + 1}] {kind} #{c.get('id')}" if c.get("id") else f"[{i + 1}] {kind}"
    if kind == "circuit":
        code = _code_lines(src)
        body = f" ({len(code)} lines): {_short('; '.join(code).replace(';;', ';'), LINE_CHARS)}" if code else ": empty"
        if c.get("error"):
            body += f"  ! {_short(str(c['error']), 100)}"
        if q.get("params"):
            body += "  params " + ", ".join(f"{k}={_num(v)}" for k, v in q["params"].items())
        return head + body
    if kind in ("run", "sweep"):
        target = index.get(q.get("circuit"))
        on = f" on [{target + 1}]" if target is not None else " on (no circuit)"
        return f"{head}{on}: {_settings(q)} -> {_output(q, bool(c.get('stale')))}"
    first = next((s.strip() for s in src.splitlines() if s.strip()), "")
    return f"{head}: {_short(first) if first else 'empty'}"


def _problems(cells: list[dict], index: dict) -> list[str]:
    out = []
    for i, c in enumerate(cells):
        q = c.get("qtless") or {}
        if c.get("error"):
            out.append(f"[{i + 1}] circuit error: {_short(str(c['error']), 120)}")
        if (q.get("output") or {}).get("error"):
            out.append(f"[{i + 1}] {_kind(c)} failed: {_short(str(q['output']['error']), 120)}")
        if _kind(c) in ("run", "sweep") and q.get("circuit") not in index:
            out.append(f"[{i + 1}] {_kind(c)} has no circuit")
    return out


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n].rstrip() + f"\n… ({len(text) - n} more characters left out)"


def _full(sel: int, cells: list[dict], index: dict) -> str:
    if not 0 <= sel < len(cells):
        return "No cell is selected."
    c = cells[sel]
    q, kind = c.get("qtless") or {}, _kind(c)
    src = str(c.get("source") or "")
    if kind in ("run", "sweep"):
        text = f"Selected cell [{sel + 1}], a {kind} cell: {_settings(q)} -> {_output(q, bool(c.get('stale')))}"
        t = index.get(q.get("circuit"))
        if t is not None:
            vals = (cells[t].get("qtless") or {}).get("params") or {}
            with_vals = f" (values {', '.join(f'{k}={_num(v)}' for k, v in vals.items())})" if vals else ""
            text += (f"\nIts circuit, cell [{t + 1}]{with_vals}:\n```qasm\n"
                     f"{_cut(str(cells[t].get('source') or '').rstrip(), FULL_CHARS)}\n```")
        return text
    lang = "qasm" if kind == "circuit" else ""
    return f"Selected cell [{sel + 1}] ({kind}) in full:\n```{lang}\n{_cut(src.rstrip(), FULL_CHARS)}\n```"


def _clean(c: dict) -> dict:
    """A cell from the page with the shapes the outline reads: a qtless dict, its output a dict."""
    q = c.get("qtless") if isinstance(c.get("qtless"), dict) else {}
    if "output" in q and not isinstance(q["output"], dict):
        q = {**q, "output": None}
    if not isinstance(q.get("params"), dict):
        q = {**q, "params": {}}
    return {**c, "qtless": q or None}


def notebook_outline(nb: dict, limit: int = OUTLINE_MAX_CHARS) -> str:
    """The `<notebook>` block for a notebook snapshot; at most `limit` characters."""
    cells = [_clean(c) for c in (nb.get("cells") or []) if isinstance(c, dict)]
    sel = nb.get("sel") if isinstance(nb.get("sel"), int) else -1
    index = {c.get("id"): i for i, c in enumerate(cells) if c.get("id")}
    path = nb.get("path") or "untitled"
    selected = f"[{sel + 1}]" if 0 <= sel < len(cells) else "none"
    head = f'<notebook path="{path}" cells="{len(cells)}" selected="{selected}">'
    lines = [_line(i, c, index) + ("   <- selected" if i == sel else "") for i, c in enumerate(cells)]
    problems = _problems(cells, index)
    tail = (["problems:"] + [f"  {p}" for p in problems[:20]] if problems else []) + [_full(sel, cells, index), "</notebook>"]

    def text(keep: set[int]) -> str:
        body, gap = [], 0
        for i, line in enumerate(lines):
            if i in keep:
                if gap:
                    body.append(f"… {gap} cell{'s' if gap > 1 else ''} left out")
                    gap = 0
                body.append(line)
            else:
                gap += 1
        if gap:
            body.append(f"… {gap} cell{'s' if gap > 1 else ''} left out")
        return "\n".join([head] + body + tail)

    keep = set(range(len(lines)))
    out = text(keep)
    if len(out) <= limit:
        return out
    # drop the cells farthest from the selected one first; it and its neighbours stay
    centre = sel if 0 <= sel < len(cells) else 0
    for i in sorted(keep, key=lambda i: -abs(i - centre)):
        if abs(i - centre) <= 1:
            break
        keep.discard(i)
        out = text(keep)
        if len(out) <= limit:
            return out
    return _cut(out, limit - 60) + "\n</notebook>"
