"""OpenQASM 2 subset and OpenQASM 3 basics: import and export (export is OpenQASM 2).

Supported: qreg (several registers are concatenated), every gate in the qtless
library plus common aliases, register broadcast (`h q;`), parameter
expressions with pi and + - * / ( ), and free identifiers as symbolic
parameters (`rzz(2*gamma) q[0],q[1];`), which become qtless Params.
creg, measure, barrier and include are accepted and ignored.

OpenQASM 3: `qubit[n] q;` and `qubit q;` declare qubits; `bit`, `input`/`output`
declarations and `c = measure q;` are ignored (an input angle stays a symbolic parameter);
pi, π, tau, τ and euler are constants. A `gate` definition is skipped when qtless already has
a gate of that name (exporters such as qiskit write out rzz this way) and refused otherwise.
Gate modifiers (ctrl @, inv @), control flow and classical variables are refused with the line.

`canonical()` is the deterministic text of a circuit: `dumps()` with every float
written as its shortest exact repr, so a 1-ulp change shows; `circuit_hash()` is its SHA-256.
"""
from __future__ import annotations

import hashlib
import math
import re

from .circuit import Circuit, Param
from .gates import GATES

GATE_ALIASES = {"cnot": "cx", "u": "u3", "u1": "p", "phase": "p", "cphase": "cp", "toffoli": "ccx", "id": "i",
           "cu1": "cp"}
IGNORED = {"openqasm", "include", "creg", "measure", "barrier", "reset", "bit", "input", "output"}
UNSUPPORTED = {"const", "def", "for", "while", "if", "else", "let", "float", "int", "uint", "bool", "angle",
               "complex", "duration", "stretch", "box", "switch", "gphase", "defcal", "cal", "extern",
               "return", "break", "continue", "end", "delay"}
_CONSTS = {"pi": math.pi, "π": math.pi}
_CONSTS3 = {**_CONSTS, "tau": 2 * math.pi, "τ": 2 * math.pi, "euler": math.e}


class QasmError(ValueError):
    def __init__(self, msg: str, line: int):
        super().__init__(f"line {line}: {msg}")
        self.line = line


# -- expressions: a value is (const, coeff, name) meaning coeff*name + const ----
_TOK = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][-+]?\d+)?|\.\d+(?:[eE][-+]?\d+)?)|([^\W\d]\w*)|(.))")


def _tokens(s: str):
    out = []
    for m in _TOK.finditer(s):
        num, ident, op = m.groups()
        if num is not None:
            out.append(("num", float(num)))
        elif ident is not None:
            out.append(("id", ident))
        elif op is not None and not op.isspace():
            out.append(("op", op))
    return out


class _Expr:
    def __init__(self, text: str, line: int, consts: dict = _CONSTS):
        self.t = _tokens(text)
        self.consts = consts
        self.i = 0
        self.line = line

    def err(self, msg):
        raise QasmError(msg, self.line)

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self):
        v = self.sum()
        if self.i != len(self.t):
            self.err(f"unexpected {self.peek()[1]!r} in expression")
        return v

    def sum(self):
        v = self.prod()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            w = self.prod()
            v = _add(v, w if op == "+" else _scale(w, -1.0), self)
        return v

    def prod(self):
        v = self.unary()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            w = self.unary()
            if op == "*":
                if v[2] and w[2]:
                    self.err("product of two parameters is not linear")
                v = _scale(w, v[0]) if not v[2] else _scale(v, w[0])
            else:
                if w[2]:
                    self.err("division by a parameter is not supported")
                if w[0] == 0:
                    self.err("division by zero")
                v = _scale(v, 1.0 / w[0])
        return v

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take()
            return _scale(self.unary(), -1.0)
        if self.peek() == ("op", "+"):
            self.take()
            return self.unary()
        kind, val = self.take()
        if kind == "num":
            return (val, 0.0, None)
        if kind == "id":
            if val in self.consts:
                return (self.consts[val], 0.0, None)
            return (0.0, 1.0, val)
        if (kind, val) == ("op", "("):
            v = self.sum()
            if self.take() != ("op", ")"):
                self.err("missing ')'")
            return v
        self.err(f"unexpected {val!r} in expression")


def _scale(v, c):
    return (v[0] * c, v[1] * c, v[2])


def _add(a, b, ctx):
    if a[2] and b[2] and a[2] != b[2]:
        ctx.err("a gate parameter may depend on only one symbol")
    return (a[0] + b[0], a[1] + b[1], a[2] or b[2])


def _to_param(v):
    const, coeff, name = v
    return Param(name, coeff, const) if name else const


# -- statements ----------------------------------------------------------------
_STMT = re.compile(r"^([A-Za-z_]\w*)\s*(?:\((.*)\))?\s*(.*)$", re.S)
_ARG = re.compile(r"^([A-Za-z_]\w*)\s*(?:\[\s*(\d+)\s*\])?$")


def _split_params(s: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "," and depth == 0:
            out.append(cur)
            cur = ""
            continue
        depth += ch == "("
        depth -= ch == ")"
        cur += ch
    if cur.strip():
        out.append(cur)
    return out


_GATE_DEF = re.compile(r"\bgate\s+([A-Za-z_]\w*)[^{;]*\{[^}]*\}")


def _skip_gate_def(m: re.Match, text: str) -> str:
    """A definition of a gate qtless already has becomes blank lines; any other is refused."""
    name = m.group(1).lower()
    if GATE_ALIASES.get(name, name) not in GATES:
        raise QasmError("custom gate definitions are not supported yet", text.count("\n", 0, m.start()) + 1)
    return "\n" * m.group().count("\n")


def parse(text: str, max_qubits: int = 100_000, max_ops: int = 2_000_000, lines: list | None = None) -> Circuit:
    """`lines`, when given, gets each op's source line (1-based), one per op of the circuit."""
    regs: dict[str, tuple[int, int]] = {}
    total = 0
    pending = []  # (line, name, params, args)
    stmts = []
    v3 = re.match(r"\s*(?://[^\n]*\n\s*)*OPENQASM\s+3", text) is not None
    text = _GATE_DEF.sub(lambda m: _skip_gate_def(m, text), text)
    for lineno, raw in enumerate(text.splitlines(), 1):
        code = raw.split("//", 1)[0]
        for part in code.split(";"):
            if part.strip():
                stmts.append((lineno, part.strip()))
    for lineno, st in stmts:
        low = st.lower()
        hm = re.match(r"[a-z_]\w*", low)
        head = hm.group() if hm else ""
        if head in IGNORED or re.match(r"[a-z_]\w*\s*(\[\s*\d+\s*\])?\s*=\s*measure\b", low):
            continue
        if head in UNSUPPORTED:
            raise QasmError(f"{head!r} is not supported", lineno)
        if "@" in st:
            raise QasmError("gate modifiers (ctrl @, inv @, pow @) are not supported", lineno)
        if head == "qubit":
            m = re.match(r"qubit\s*(?:\[\s*(\d+)\s*\])?\s*([A-Za-z_]\w*)$", st)
            if not m:
                raise QasmError("expected 'qubit[size] name' or 'qubit name'", lineno)
            size = int(m.group(1) or 1)
            regs[m.group(2)] = (total, size)
            total += size
            if total > max_qubits:
                raise QasmError(f"more than {max_qubits} qubits", lineno)
            continue
        if head == "qreg":
            m = re.match(r"qreg\s+([A-Za-z_]\w*)\s*\[\s*(\d+)\s*\]$", st)
            if not m:
                raise QasmError("expected 'qreg name[size]'", lineno)
            size = int(m.group(2))
            regs[m.group(1)] = (total, size)
            total += size
            if total > max_qubits:
                raise QasmError(f"more than {max_qubits} qubits", lineno)
            continue
        if head == "gate":
            raise QasmError("custom gate definitions are not supported yet", lineno)
        m = _STMT.match(st)
        if not m:
            raise QasmError(f"cannot parse {st!r}", lineno)
        pending.append((lineno, m.group(1).lower(), m.group(2), m.group(3)))
        if len(pending) > max_ops:
            raise QasmError(f"more than {max_ops} operations", lineno)
    if not regs:
        raise QasmError("no qreg declared", 1)
    circ = Circuit(total)
    for lineno, name, ptxt, atxt in pending:
        name = GATE_ALIASES.get(name, name)
        params = [_to_param(_Expr(p, lineno, _CONSTS3 if v3 else _CONSTS).parse()) for p in _split_params(ptxt or "")]
        if name == "u2":  # u2(phi, lambda) = u3(pi/2, phi, lambda)
            name, params = "u3", [math.pi / 2, *params]
        if name not in GATES:
            raise QasmError(f"unknown gate {name!r}", lineno)
        g = GATES[name]
        if len(params) != g.num_params:
            raise QasmError(f"{name} takes {g.num_params} parameter(s), got {len(params)}", lineno)
        groups = []
        for a in [x.strip() for x in atxt.split(",") if x.strip()]:
            am = _ARG.match(a)
            if not am or am.group(1) not in regs:
                raise QasmError(f"unknown qubit {a!r}", lineno)
            off, size = regs[am.group(1)]
            if am.group(2) is None:
                groups.append([off + i for i in range(size)])
            else:
                i = int(am.group(2))
                if i >= size:
                    raise QasmError(f"{a} is out of range (register size {size})", lineno)
                groups.append([off + i])
        if len(groups) != g.num_qubits:
            raise QasmError(f"{name} acts on {g.num_qubits} qubit(s), got {len(groups)}", lineno)
        width = max(len(x) for x in groups)
        if any(len(x) not in (1, width) for x in groups):
            raise QasmError("register sizes do not match for broadcast", lineno)
        for k in range(width):
            qs = [x[0] if len(x) == 1 else x[k] for x in groups]
            try:
                circ.append(name, qs, params)
            except ValueError as e:
                raise QasmError(str(e), lineno) from None
            if lines is not None:
                lines.append(lineno)
    return circ


def _fmt(p) -> str:
    if isinstance(p, Param):
        s = p.name if p.scale == 1 else ("-" + p.name if p.scale == -1 else f"{_num(p.scale)}*{p.name}")
        if p.offset:
            s += f"{'+' if p.offset > 0 else '-'}{_num(abs(p.offset))}"
        return s
    return _num(float(p))


def fmt_param(p) -> str:
    """A gate parameter for a diagram or the IDE: a symbolic parameter as its expression, a
    multiple of π as such (π/2, -π/4), any other number to three figures."""
    if isinstance(p, Param):
        return _fmt(p)
    v = float(p)
    for k in (1, 2, 3, 4, 6, 8):
        for s in (1, -1):
            if abs(v - s * math.pi / k) < 1e-9:
                return ("-" if s < 0 else "") + ("π" if k == 1 else f"π/{k}")
    return f"{v:.3g}"


def _num(x: float) -> str:
    x = float(x)
    if not math.isfinite(x):
        raise ValueError(f"angles must be finite to write QASM, got {x}")
    r = repr(x + 0.0)  # + 0.0 turns -0.0 into 0.0: equal values, equal text
    return r[:-2] if r.endswith(".0") else r


def dumps(circ: Circuit) -> str:
    lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', f"qreg q[{circ.num_qubits}];"]
    for op in circ.ops:
        ps = f"({', '.join(_fmt(p) for p in op.params)})" if op.params else ""
        lines.append(f"{op.name}{ps} {','.join(f'q[{q}]' for q in op.qubits)};")
    return "\n".join(lines) + "\n"


def canonical(circ: Circuit) -> str:
    """Deterministic OpenQASM text: equal circuits give equal text, and parse() returns the
    same ops exactly (floats as shortest round-trip repr, symbolic parameters kept)."""
    return dumps(circ)


def circuit_hash(circ: Circuit) -> str:
    """SHA-256 hex digest of canonical(circ)."""
    return hashlib.sha256(canonical(circ).encode()).hexdigest()
