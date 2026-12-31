"""How the store's records read back: the timestamp it writes, a stored observable and a stored
exactness as text, sample counts as a reply. A leaf: the store, the evaluator, the tools and the web
server format with it."""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timezone


def now() -> str:
    """UTC, ISO 8601 with microseconds: what the store writes into created_at and friends."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def obs_text(stored: str | None) -> str | None:
    """A stored observable (JSON terms) as Pauli text, 'Z0 Z1 + 0.5*X2'."""
    if stored is None:
        return None
    parts = []
    for c, ps in json.loads(stored):
        label = " ".join(f"{p}{q}" for q, p in sorted(ps.items(), key=lambda kv: int(kv[0]))) or "I"
        parts.append(label if c == 1 else f"{c:g}*{label}")
    return " + ".join(parts)


def counts(samples: Mapping[str, int], top: int = 64) -> dict:
    """Sample counts for a reply: the `top` most frequent as (bitstring, count) pairs, how many
    distinct strings there were, and the shots they sum to."""
    ranked = sorted(samples.items(), key=lambda kv: -kv[1])
    return {"counts": ranked[:top], "distinct": len(ranked), "shots": sum(samples.values())}


def ex_text(stored: str) -> str:
    """A stored exactness (JSON) as 'kind ±bound ~±estimate'."""
    e = json.loads(stored)
    out = e["kind"]
    if e.get("bound"):
        out += f" ±{e['bound']:.2g}"
    if e.get("estimate"):
        out += f" ~±{e['estimate']:.2g}"
    return out
