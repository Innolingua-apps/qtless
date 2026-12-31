"""Circuit loading (OpenQASM text, a JSON circuit, a file, a family, a recipe on a graph) and the
text diagram. No `mcp` here, so the web server loads circuits without that extra."""
from __future__ import annotations

import json
import os
from contextvars import ContextVar
from pathlib import Path

from .. import families, qasm, recipe, suites
from ..circuit import Circuit
from ..recipe import RecipeError
from ..store import Store
from ..suites import SuiteError

MAX_DIAGRAM_QUBITS, MAX_DIAGRAM_OPS = 16, 60


MAX_CIRCUIT_FILE_BYTES = 256 << 20


circuit_root: ContextVar[Path | None] = ContextVar("qtless_circuit_root", default=None)  # before QTLESS_CIRCUIT_ROOT


class CircuitError(ValueError):
    """A circuit that does not parse: `where` is {"line": n} for QASM or {"op": i} for JSON."""

    def __init__(self, message: str, **where):
        super().__init__(message)
        self.where = where


def _circuit_root() -> Path:
    return Path(circuit_root.get() or os.environ.get("QTLESS_CIRCUIT_ROOT") or os.getcwd()).resolve()


def _read_circuit_file(path, root: Path | None = None) -> str | dict:
    root = root or _circuit_root()
    if not isinstance(path, str) or not path:
        raise CircuitError("path must be a file name")
    p = (root / path).resolve()
    if not p.is_relative_to(root):
        raise CircuitError(f"path {path!r} is outside {root} (set QTLESS_CIRCUIT_ROOT to allow another directory)")
    if not p.is_file():
        raise CircuitError(f"no file {path!r} under {root}")
    if p.stat().st_size > MAX_CIRCUIT_FILE_BYTES:
        raise CircuitError(f"{path!r} is larger than {MAX_CIRCUIT_FILE_BYTES >> 20} MiB")
    text = p.read_text(encoding="utf-8")
    if p.suffix == ".json":
        try:
            data = json.loads(text)
        except ValueError as e:
            raise CircuitError(f"{path!r} is not valid JSON: {e}") from None
        if not isinstance(data, dict) or "path" in data:
            raise CircuitError(f"{path!r} must hold a JSON circuit object")
        return data
    return text


def load_circuit(circuit: str | dict, root: Path | None = None) -> Circuit:
    """OpenQASM 2/3 text, or JSON {"num_qubits": n, "ops": [{"gate", "qubits", "params"}]} where a
    param is a number or an expression such as "2*gamma" (a symbolic parameter), or
    {"path": file} (QASM, or JSON when it ends in .json; under QTLESS_CIRCUIT_ROOT, default the
    working directory; `root` overrides it), or {"family": name, ...} (see families.py), or
    {"recipe": {...}, "graph": {"n", "edges", "weights"?}, "p": k} (a QAOA-style recipe, see
    qtless/recipes.md; the graph may be {"suite": name, "instance": k};
    errors are RecipeError or SuiteError, not CircuitError)."""
    if isinstance(circuit, dict) and "path" in circuit:
        circuit = _read_circuit_file(circuit["path"], root)
    if isinstance(circuit, dict) and "recipe" in circuit:
        for k in sorted(set(circuit) - {"recipe", "graph", "p"}, key=str):
            raise RecipeError(str(k), f"unknown top-level field {k!r} next to a recipe",
                              'a recipe circuit is {"recipe": {...}, "graph": {...}, "p": k}')
        graph = circuit.get("graph")
        if isinstance(graph, dict) and "suite" in graph:  # an instance of a frozen suite
            for k in sorted(set(graph) - {"suite", "instance"}, key=str):
                raise SuiteError(f"graph.{k}", f"unknown field {k!r} next to a suite",
                                 '{"suite": name, "instance": k} names an instance; or give {"n", "edges"}')
            with Store() as s:
                graph = suites.instance_graph(s, graph["suite"], graph.get("instance"))
        return recipe.build(circuit["recipe"], graph, circuit.get("p"))
    if isinstance(circuit, dict) and "family" in circuit:
        try:
            return families.build(circuit)
        except families.FamilyError as e:
            raise CircuitError(str(e)) from None
    if isinstance(circuit, str):
        try:
            return qasm.parse(circuit)
        except qasm.QasmError as e:
            raise CircuitError(str(e).split(": ", 1)[-1], line=e.line) from None
    if not isinstance(circuit, dict):
        raise CircuitError("circuit must be OpenQASM text or a JSON object")
    n = circuit.get("num_qubits")
    if not isinstance(n, int) or n < 1:
        raise CircuitError("num_qubits must be a positive integer")
    c = Circuit(n)
    for i, op in enumerate(circuit.get("ops") or []):
        try:
            params = [p if isinstance(p, (int, float)) else qasm._to_param(qasm._Expr(str(p), 0).parse())
                      for p in op.get("params") or []]
            c.append(str(op.get("gate", "")), op.get("qubits") or [], params)
        except (ValueError, TypeError, AttributeError) as e:
            raise CircuitError(str(e).split(": ", 1)[-1] if isinstance(e, qasm.QasmError) else str(e),
                               op=i) from None
    return c


def _label(op) -> list[str]:
    """One cell per qubit of op, in op.qubits order."""
    ps = f"({','.join(qasm.fmt_param(p) for p in op.params)})" if op.params else ""
    name = op.name.upper()
    if op.name == "cx":
        return ["●", "X"]
    if op.name == "ccx":
        return ["●", "●", "X"]
    if op.name in ("cy", "cz"):
        return ["●", name[1]]
    if op.name in ("cp", "crz"):
        return ["●", name[1:] + ps]
    if op.name == "swap":
        return ["x", "x"]
    return [name + ps] * len(op.qubits)


def diagram(c: Circuit) -> str:
    """Text drawing, ops packed into columns; a multi-qubit gate blocks the qubits between its ends."""
    cols: list[dict[int, str]] = []
    level = [0] * c.num_qubits
    for op in c.ops:
        lo, hi = min(op.qubits), max(op.qubits)
        k = max(level[lo:hi + 1])
        if k == len(cols):
            cols.append({})
        cells = dict(zip(op.qubits, _label(op)))
        for q in range(lo, hi + 1):
            cols[k][q] = cells.get(q, "│")
            level[q] = k + 1
    width = len(f"q{c.num_qubits - 1}")
    rows = []
    for q in range(c.num_qubits):
        parts = [f"q{q}".ljust(width) + ": ─"]
        for col in cols:
            w = max(len(v) for v in col.values())
            parts.append(col.get(q, "─").center(w, "─") + "─")
        rows.append("".join(parts))
    return "\n".join(rows)
