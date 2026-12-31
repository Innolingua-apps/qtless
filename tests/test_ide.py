"""The IDE page: served at /ide with its shell, modules and stylesheet."""
import re
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from qtless import server


@pytest.fixture
def base():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.status, r.headers.get("Content-Type", ""), r.read().decode()


def test_ide_page_has_the_shell_regions(base):
    status, ctype, html = get(base + "/ide")
    assert status == 200 and ctype.startswith("text/html")
    for region in ("menubar", "toolbar", "explorer", "split-explorer", "tabs", "notebook",
                   "split-ai", "ai", "statusbar"):
        assert f'id="{region}"' in html, region


def test_ide_assets_resolve(base):
    _, _, html = get(base + "/ide")
    refs = re.findall(r'(?:href|src)="([^"#:]+\.(?:css|js))"', html)
    assert "ide/main.js" in refs and "ide/ide.css" in refs
    for ref in refs:
        status, _, body = get(f"{base}/{ref}")
        assert status == 200 and body, ref
    _, ctype, main = get(base + "/ide/main.js")
    assert "javascript" in ctype and 'from "./shell.js"' in main
    assert get(base + "/ide/shell.js")[0] == 200


def test_ide_module_imports_resolve(base):
    """Every relative import in the IDE's modules (commands, menus, palette) loads."""
    seen, todo = set(), ["ide/main.js"]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        status, _, src = get(f"{base}/{path}")
        assert status == 200, path
        folder = path.rsplit("/", 1)[0]
        for ref in re.findall(r'^import [^;]*?from "(\.{1,2}/[^"]+)"', src, re.M):
            parts = folder.split("/")
            for seg in ref.split("/"):
                if seg == "..":
                    parts.pop()
                elif seg != ".":
                    parts.append(seg)
            todo.append("/".join(parts))
    assert {"ide/shell.js", "ide/commands.js", "ide/menus.js", "ide/palette.js"} <= seen
