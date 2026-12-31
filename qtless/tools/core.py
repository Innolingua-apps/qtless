"""The in-process tool registry, the tool errors (`Fail`, `_user_errors`) and the ContextVars a
caller sets for its turn (the search run, the review channel)."""
from __future__ import annotations

import copy
import functools
import inspect
import logging
import sqlite3
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.mcpserver.tools import Tool
from pydantic import ValidationError

from .. import jobs
from ..errors import HintedError, NotFound, format_error
from .circuits import CircuitError

_SDK_PREFIX = "Error executing tool "
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    fn: Callable
    parameters: dict


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Any = None
    error: str = ""


search_run: ContextVar[str | None] = ContextVar("qtless_search_run", default=None)  # tags candidates, decisions
# the channel a search review came through, stamped as its reviewed_by: the chat and the
# IDE's routes set theirs; a call from an MCP client keeps the default
review_channel: ContextVar[str] = ContextVar("qtless_review_channel", default="mcp")


class _Progress:
    """Stands in for the MCP Context inside a tool: only report_progress is used (jobs)."""

    def __init__(self, callback):
        self.callback = callback

    async def report_progress(self, progress: float, total: float | None = None, message: str | None = None):
        if self.callback is not None:
            self.callback(progress, total)

    async def debug(self, message: str, **extra):  # the MCP Context's log calls: no client to send them to
        pass

    info = warning = error = debug


class Registry:
    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def tool(self, description: str):
        def register(fn):
            t = Tool.from_function(fn, description=description)
            if t.name in self._tools:
                raise ValueError(f"tool {t.name!r} is registered twice")
            self._tools[t.name] = t
            return fn
        return register

    def specs(self) -> list[ToolSpec]:
        return [self.get(name) for name in self._tools]

    def get(self, name: str) -> ToolSpec:
        t = self._tools[name]
        return ToolSpec(t.name, t.description, t.fn, copy.deepcopy(t.parameters))  # callers may edit theirs

    async def call(self, name: str, arguments: dict | None, progress=None) -> ToolResult:
        t = self._tools.get(name)
        if t is None:
            return ToolResult(False, error=format_error("unknown_tool", f"no tool {name!r}", f"use one of {', '.join(self._tools)}"))
        try:
            return ToolResult(True, data=await t.run(arguments or {}, _Progress(progress)))
        except UnexpectedToolError as e:  # a crash (a ToolError subclass): its text is not for the model
            _log.error("tool %s crashed", name, exc_info=e.__cause__ or e)
            return ToolResult(False, error=format_error("internal_error", f"{name} failed",
                                                        "report this; try another tool or other arguments"))
        except ToolError as e:
            if isinstance(e.__cause__, ValidationError):
                return ToolResult(False, error=argument_error(name, e.__cause__))
            text = str(e)
            prefix = f"{_SDK_PREFIX}{name}: "
            return ToolResult(False, error=text[len(prefix):] if text.startswith(prefix) else text)
        except Exception:  # noqa: BLE001 - nothing may escape into the agent loop
            _log.exception("tool %s crashed", name)
            return ToolResult(False, error=format_error("internal_error", f"{name} failed",
                                                        "report this; try another tool or other arguments"))


registry = Registry()


def argument_error(name: str, e: ValidationError) -> str:
    """A tool's arguments that fail its schema, as '[invalid_arguments] ...' naming each
    argument (pydantic's own text lists every branch of a union, with links)."""
    why: dict[str, list[str]] = {}
    for err in e.errors(include_url=False, include_input=False):
        msgs = why.setdefault(str(err["loc"][0]) if err["loc"] else "arguments", [])
        if err["msg"] not in msgs:
            msgs.append(err["msg"])
    said = "; ".join(f"{k}: {' or '.join(v)}" for k, v in why.items())
    return format_error("invalid_arguments", f"{name}: {said}", "fix those arguments; the tool's schema gives each one's type")


INSTRUCTIONS = ("Quantum circuit simulator that picks the simulation method per circuit and reports how exact "
                 "each number is. Usual flow: circuit_validate (or circuit_describe) a new circuit, plan when "
                 "unsure it fits, run (record=true for results worth keeping), sweep for parameter landscapes, "
                 "then run_annotate to note what a run showed. Leave method=auto unless testing a method. "
                 "Always report a value together with its exactness: 'exact' is exact; 'bounded' means "
                 "|error| <= bound for certain; 'estimated' means the error is about `estimate`, not "
                 "guaranteed; 'sampled' means shot noise. Errors read '[code] message' then 'Next:' with "
                 "the fix to try. Algorithm search (MaxCut): recipe_help gives the recipe grammar; "
                 "recipe_validate a recipe, candidate_add it to a "
                 "project with a parent and rationale, evaluate it on a suite's dev split (3reg-small first), "
                 "read leaderboard, confirm on held_out, then candidate_decide citing the evaluation ids. "
                 "Compare only like with like: same suite, split, p and protocol. search_start hands that loop "
                 "to an autonomous run (it spends money; follow it with search_status, stop it with search_stop); "
                 "the person reviews its decisions through search_review.")


class Fail(Exception):
    """A tool error a model can act on: a stable code, a plain message, and the next step."""

    def __init__(self, code: str, message: str, suggestion: str):
        super().__init__(message)
        self.code, self.message, self.suggestion = code, message, suggestion


def _user_errors(fn):
    """Turn the caller's mistakes into `[code] message / Next: step` ToolErrors. The SDK hides the
    text of anything that is not a ToolError, so nothing here may escape as a bare exception."""
    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def async_wrapper(*args, **kwargs):
            try:
                return await fn(*args, **kwargs)
            except (*_USER_ERRORS, jobs.Cancelled) as e:
                raise _tool_error(e) from None
        return async_wrapper

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _USER_ERRORS as e:
            raise _tool_error(e) from None
    return wrapper


_NOT_FOUND_NEXT = {
    "run": "list run ids with runs_query (by note text, tag, method or date)",
    "project": "list projects with project_list, or create one with project_create",
    "search run": "list search runs with search_status",
    "decision": "list decisions with search_review",
    "circuit": "run circuit_describe on the circuit text to store it",
}


def _tool_error(e: Exception) -> ToolError:
    if isinstance(e, Fail):
        f = e
    elif isinstance(e, jobs.TimedOut):
        rid = getattr(e, "run_id", None)
        f = Fail("timed_out", str(e) + (f"; the attempt is stored as run {rid}" if rid else ""),
                 "raise timeout_s, or make the job cheaper: plan shows the method and its cost (an observable "
                 "instead of shots, fewer points, a larger min_coeff or a smaller max_bond)")
    elif isinstance(e, jobs.Cancelled):  # asked for by the person, through the chat app
        rid = getattr(e, "run_id", None)
        stored = f"; the partial run is stored as {rid}" if rid else ""
        if search_run.get() is not None:  # inside an autonomous search run no person is there to ask
            f = Fail("cancelled", "this job was cancelled because the run is stopping" + stored,
                     "nothing; end the round")
        else:
            f = Fail("cancelled", "the person cancelled this job" + stored,
                     "ask the person what to do next before running it again")
    elif isinstance(e, CircuitError):
        where = "".join(f" at {k} {v}" for k, v in e.where.items())
        f = Fail("circuit_invalid", f"{e}{where}",
                 f"fix the circuit{where}; circuit_validate checks a circuit without running it")
    elif isinstance(e, MemoryError):
        f = Fail("too_large", str(e),
                 "ask for an observable instead of shots (that enables the light-cone, tensor-network and "
                 "Pauli-propagation methods), leave method='auto', or use fewer qubits; plan shows what "
                 "each method would need")
    elif isinstance(e, NotFound):  # the store's "no run ...", "no project named ..."
        f = Fail(e.code, str(e), _NOT_FOUND_NEXT.get(e.kind, "check the name or id; the matching list tool shows what exists"))
    elif isinstance(e, HintedError):  # a recipe, suite, search or evaluation mistake, under its own code
        f = Fail(e.code, str(e), e.hint)
    elif isinstance(e, sqlite3.OperationalError):  # e.g. "database is locked" on a review's transaction
        f = Fail("busy", f"the store is busy ({e})", "try again in a moment")
    else:
        f = Fail("invalid_request", str(e),
                 "check the arguments against this tool's description; plan shows what would run")
    return ToolError(format_error(f.code, f.message, f.suggestion))


_USER_ERRORS = (Fail, CircuitError, MemoryError, KeyError, ValueError, sqlite3.OperationalError)  # what a tool turns into a ToolError
