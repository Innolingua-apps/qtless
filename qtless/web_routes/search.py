"""The Search view's routes, /api/search/*: the search tools (search_status, search_start,
search_stop, search_review) called with the request body, so the IDE gets what an MCP client gets,
and every run as a row. Private, and the POSTs JSON only: a run spends money. The tools need the
mcp extra, so they are imported per call."""
from __future__ import annotations

from .route import ApiError, Route


def _search_tool(name: str):
    """A /api/search/* route: the search tool `name` called with the request body, so the
    IDE's Search view gets what an MCP client gets; a tool error is a 400 with its text."""
    def call(body):
        import inspect

        from mcp.server.mcpserver.exceptions import ToolError

        from .. import tools

        fn = getattr(tools, name)
        if not isinstance(body, dict):
            raise ApiError(f"[invalid_request] the body is a JSON object of {name}'s arguments", 400)
        if "run" in body and not isinstance(body["run"], str):
            raise ApiError(f"[invalid_request] run is a search run id (a string), not {body['run']!r}\n"
                           "Next: send the id from /api/search/runs", 400)
        try:  # only the arguments are the request's fault; a TypeError inside the tool is a bug (500)
            inspect.signature(fn).bind(**body)
        except TypeError as e:
            raise ApiError(f"[invalid_request] {e}\nNext: send the arguments {name} takes, "
                           f"{', '.join(inspect.signature(fn).parameters)}", 400) from None
        token = tools.review_channel.set("ide")  # a review from the Search view
        try:
            return fn(**body)
        except ToolError as e:
            raise ApiError(str(e), 400) from None
        finally:
            tools.review_channel.reset(token)
    return call


def api_search_runs(body):
    """Every search run, one row each (newest first); one project's when `project` is given."""
    rows = _search_tool("search_status")({})["runs"]
    project = body.get("project")
    return {"runs": [r for r in rows if project is None or r["project"] == project]}


_JSON = "search requests are application/json"
ROUTES = {
    ("GET", "/api/search/runs"): Route(api_search_runs, private=True),
    ("POST", "/api/search/status"): Route(_search_tool("search_status"), private=True, json_only=_JSON),
    ("POST", "/api/search/start"): Route(_search_tool("search_start"), private=True, json_only=_JSON),
    ("POST", "/api/search/stop"): Route(_search_tool("search_stop"), private=True, json_only=_JSON),
    ("POST", "/api/search/review"): Route(_search_tool("search_review"), private=True, json_only=_JSON),
}
