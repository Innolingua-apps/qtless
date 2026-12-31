"""The IDE's files, /api/fs/*: the workspace folder (--workspace, else QTLESS_WORKSPACE, else
~/qtless-workspace) listed, read and written through qtless.workspace, which refuses what it does
not serve. Private and JSON only: a page elsewhere must not read or write the files."""
from __future__ import annotations

import os

from ..workspace import FsError, Workspace
from .route import ApiError, Route

DEFAULT_WORKSPACE = "~/qtless-workspace"
_workspace: Workspace | None = None


def current() -> Workspace:
    """The workspace the routes serve: the one `use` opened, else QTLESS_WORKSPACE or the default."""
    global _workspace
    if _workspace is None:
        _workspace = Workspace(os.environ.get("QTLESS_WORKSPACE") or DEFAULT_WORKSPACE)
    return _workspace


def use(root: str | os.PathLike) -> Workspace:
    """Open `root` (created if missing) as the workspace every route serves from now on."""
    global _workspace
    _workspace = Workspace(root)
    return _workspace


def _fs(fn) -> Route:
    """A workspace operation as a route: body fields are its arguments, refusals keep their status."""
    def route(body):
        try:
            return fn(current(), body)
        except FsError as e:
            raise ApiError(str(e), e.status, **e.extra) from None
    return Route(route, private=True, json_only="workspace requests are application/json")


ROUTES = {
    ("POST", "/api/fs/list"): _fs(lambda w, b: w.list(b.get("path") or "")),
    ("POST", "/api/fs/read"): _fs(lambda w, b: w.read(b.get("path"))),
    ("POST", "/api/fs/write"): _fs(lambda w, b: w.write(b.get("path"), b.get("text"), b.get("mtime"),
                                                         bool(b.get("overwrite")))),
    ("POST", "/api/fs/rename"): _fs(lambda w, b: w.rename(b.get("path"), b.get("to"))),
    ("POST", "/api/fs/delete"): _fs(lambda w, b: w.delete(b.get("path"))),
    ("POST", "/api/fs/copy"): _fs(lambda w, b: w.copy(b.get("path"), b.get("to"))),
    ("POST", "/api/fs/mkdir"): _fs(lambda w, b: w.mkdir(b.get("path"))),
}
