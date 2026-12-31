"""Pauli-sum observables."""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

import numpy as np

_LABEL = {"I": 0, "X": 1, "Z": 2, "Y": 3}
_TERM_RE = re.compile(r"([IXYZ])(\d+)")


@dataclass
class PauliSum:
    """sum_k coeff_k * P_k with P_k a sparse Pauli string {qubit: 'X'|'Y'|'Z'}."""

    terms: list[tuple[float, dict[int, str]]] = field(default_factory=list)

    @classmethod
    def parse(cls, spec: str | Mapping | Iterable | PauliSum) -> PauliSum:
        """Accepts 'Z0 Z1', a dense string like 'ZZI', {'Z0 Z1': 0.5, 'X2': 1}, or a list of those."""
        if isinstance(spec, PauliSum):
            return spec
        if isinstance(spec, str):
            return cls(_parse_sum(spec))
        if isinstance(spec, Mapping):
            return cls([(float(c), _parse_string(s)) for s, c in spec.items()])
        out = cls()
        for s in spec:
            out.terms.extend(cls.parse(s).terms)
        return out

    @classmethod
    def from_json(cls, stored: str | None) -> PauliSum | None:
        """The store's observable column back: the terms as JSON, [[coeff, {"qubit": "P"}], ...]; None for none."""
        if not stored:
            return None
        return cls([(c, {int(q): p for q, p in ps.items()}) for c, ps in json.loads(stored)])

    @property
    def support(self) -> set[int]:
        return {q for _, p in self.terms for q in p}

    def max_qubit(self) -> int:
        return max(self.support, default=-1)

    def xz_bits(self, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Dense (T, n) uint8 x and z bit arrays plus coefficients."""
        T = len(self.terms)
        x = np.zeros((T, n), dtype=np.uint8)
        z = np.zeros((T, n), dtype=np.uint8)
        c = np.empty(T)
        for t, (coeff, ps) in enumerate(self.terms):
            c[t] = coeff
            for q, p in ps.items():
                lab = _LABEL[p]
                x[t, q] = lab & 1
                z[t, q] = lab >> 1
        return x, z, c

    def remap(self, mapping: Mapping[int, int]) -> PauliSum:
        return PauliSum([(c, {mapping[q]: p for q, p in ps.items()}) for c, ps in self.terms])

    def __repr__(self) -> str:
        body = " + ".join(f"{c:g}*" + (" ".join(f"{p}{q}" for q, p in sorted(ps.items())) or "I") for c, ps in self.terms)
        return f"PauliSum({body})"


_COEF_RE = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*\*?\s*(.*)$")


def _parse_sum(text: str) -> list[tuple[float, dict[int, str]]]:
    """'0.5*Z0 Z1 + X2 - 0.25 Y3' -> terms. A plain 'Z0 Z1' is a single term."""
    terms = []
    parts = re.split(r"(?<![0-9][eE])([+-])", text)
    sign = 1.0
    for part in parts:
        if part in ("+", "-"):
            sign = -sign if part == "-" else sign
            continue
        body = part.strip()
        if not body:
            continue
        coeff = 1.0
        cm = _COEF_RE.match(body)
        if cm and not re.match(r"^[IXYZ]", body, re.I):
            coeff = float(cm.group(1))
            body = cm.group(2)
        terms.append((sign * coeff, _parse_string(body) if body else {}))
        sign = 1.0
    if not terms:
        raise ValueError("empty observable")
    return terms


def _parse_string(s: str) -> dict[int, str]:
    s = s.strip().upper()
    if not s or set(s) <= set("IXYZ"):
        return {q: p for q, p in enumerate(s) if p != "I"}
    out: dict[int, str] = {}
    toks = s.replace("*", " ").split()
    for tok in toks:
        m = _TERM_RE.fullmatch(tok)
        if not m:
            raise ValueError(f"cannot parse Pauli term {tok!r} in {s!r}")
        p, q = m.group(1), int(m.group(2))
        if q in out:
            raise ValueError(f"qubit {q} repeated in {s!r}")
        if p != "I":
            out[q] = p
    return out
