"""What a web route is: the function that answers a request's body, who may call it, and the
error it raises to answer with a status. The route modules beside this one build their ROUTES
tables from it; qtless.server joins the tables and serves them."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

WEB = Path(__file__).parents[1] / "web"  # the pages, scripts and tutorials the server serves


class ApiError(Exception):
    def __init__(self, msg: str, status: int = 400, line: int | None = None, **extra):
        super().__init__(msg)
        self.status, self.line, self.extra = status, line, extra


@dataclass(frozen=True)
class Route:
    """One (method, path) of the JSON API. fn(body) returns the answer; a `raw` route's
    fn(handler, body) writes the response itself (the chat's event streams). A `private` route acts
    as this machine's user, so it answers only where the chat does (httpsec.chat_refusal): True for
    every call, or a function of the body and the chat's refusal that returns the error for the
    bodies it refuses and None for the rest (recording a run). `json_only` is the 415 message for a
    POST that is not application/json: a page on another site can post a form here but not JSON
    without CORS, which this server never grants, so such a route cannot be driven from elsewhere."""
    fn: Callable
    private: bool | Callable[[dict, str], str | None] = False
    json_only: str | None = None
    raw: bool = False


def json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def clean(o):
    """Replace NaN/inf (not valid JSON) with None."""
    if isinstance(o, float) and not math.isfinite(o):
        return None
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    return o
