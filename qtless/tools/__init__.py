"""The qtless tools: one in-process registry that `qtless-mcp` serves and the AI loop calls
directly. Each tool is a plain function with a description; its JSON Schema is derived by the
MCP SDK itself, so what a model sees in process is what MCP clients see.

The modules: `circuits` (loading and the text diagram; no `mcp`), `core` (the registry, the
tool errors, the turn's ContextVars), `jobs_async` (the job and the GPU lock), `sim`, `projects`
and `search_tools` (the tools themselves). A name is imported from its module on first use, so
`from qtless.tools import load_circuit` works on a server without the mcp extra.

Internal: not part of the public surface (see qtless/__init__.py); it may change between versions.
"""
from __future__ import annotations

import importlib

WORKER_HERE = False  # the search worker runs in this process (qtless-server sets it): only here is its key seen

_HOME = {  # module -> the names the package exports from it
    "circuits": ("CircuitError", "circuit_root", "load_circuit", "diagram"),
    "jobs_async": ("JobControl", "job_control", "DEFAULT_TIMEOUT_S"),
    "core": ("Registry", "ToolSpec", "ToolResult", "Fail", "INSTRUCTIONS", "argument_error", "registry",
             "search_run", "review_channel"),
    "sim": ("METHODS", "info", "circuit_validate", "circuit_describe", "plan", "run", "sweep", "optimize", "baseline"),
    "projects": ("project_create", "problem_define", "problem_list", "project_list", "project_note", "project_summary",
                 "runs_query", "run_get", "run_annotate", "runs_compare"),
    "search_tools": ("recipe_help", "recipe_validate", "suite_create", "suite_list", "suite_get", "candidate_add",
                     "evaluate", "leaderboard", "candidate_decide", "search_start", "search_status", "search_stop",
                     "search_review"),
}
_MODULE_OF = {name: module for module, names in _HOME.items() for name in names}
__all__ = ["WORKER_HERE", *_MODULE_OF]


def __getattr__(name: str):
    if name in _HOME:  # a module, as an attribute: tools.sim
        return importlib.import_module(f"{__name__}.{name}")
    module = _MODULE_OF.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    if name == "registry":  # complete once every tool module has registered its tools
        for m in ("sim", "projects", "search_tools"):
            importlib.import_module(f"{__name__}.{m}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value  # from now on a plain attribute (monkeypatch and `tools.X = ...` see this one)
    return value
