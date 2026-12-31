"""The web app's JSON API, one module per concern: `sim` (the circuit, its plan, runs and sweeps,
and the page's reference data), `chat`, `ai` (settings, keys, spend), `runs` (stored runs for the
explorer), `workspace` (the IDE's files) and `search` (search runs). Each holds a ROUTES table of
`Route`s; qtless.server joins them and serves them."""
from . import ai, chat, runs, search, sim, workspace
from .route import WEB, ApiError, Route, clean, json_default

__all__ = ["WEB", "ApiError", "Route", "ai", "chat", "clean", "json_default", "runs", "search", "sim", "workspace"]
