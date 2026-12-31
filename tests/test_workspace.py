"""The IDE's workspace files, confined to the root."""
import json
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from qtless import server, web_routes, workspace
from qtless.workspace import FsError, Workspace


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path / "ws")


def _refused(fn, status=400, match=None):
    with pytest.raises(FsError, match=match) as err:
        fn()
    assert err.value.status == status
    return err.value


@pytest.mark.parametrize("bad", ["../x.md", "a/../../x.md", "a/../b.md", "/etc/passwd", "/x.md", "a\\b.md", "x\0.md"])
def test_paths_that_leave_or_dodge_the_root_are_refused(ws, bad):
    _refused(lambda: ws.read(bad))
    _refused(lambda: ws.write(bad, "x"))


def test_a_symlink_out_of_the_root_is_refused_and_not_listed(ws, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("secret")
    os.symlink(outside, ws.root / "out")
    os.symlink(outside / "secret.md", ws.root / "s.md")
    for rel in ("out/secret.md", "s.md"):
        _refused(lambda: ws.read(rel), match="outside the workspace")
        _refused(lambda: ws.write(rel, "overwritten"), match="outside the workspace")
    _refused(lambda: ws.rename("s.md", "t.md"))
    _refused(lambda: ws.delete("out"))
    _refused(lambda: ws.list("out"))
    assert ws.list()["entries"] == [] and (outside / "secret.md").read_text() == "secret"


def test_a_symlink_inside_the_root_works_and_delete_moves_the_link(ws):
    ws.write("a.md", "hello")
    os.symlink(ws.root / "a.md", ws.root / "link.md")
    assert ws.read("link.md")["text"] == "hello"
    ws.delete("link.md")
    assert ws.read("a.md")["text"] == "hello"  # the target stays


def test_only_workspace_types(ws):
    for name in ("x.py", "x.sh", "x", "x.html"):
        _refused(lambda: ws.write(name, "x"), 415)
    (ws.root / "x.py").write_text("print()")
    _refused(lambda: ws.read("x.py"), 415)
    ws.write("a.md", "x")
    _refused(lambda: ws.rename("a.md", "a.py"), 415)
    for name in ("n.ipynb", "c.qasm", "d.json", "e.md", "f.txt", "G.QASM"):
        ws.write(name, "x")
    assert [e["name"] for e in ws.list()["entries"]] == ["a.md", "c.qasm", "d.json", "e.md", "f.txt", "G.QASM",
                                                          "n.ipynb"]  # x.py is not shown


def test_size_limit(ws, monkeypatch):
    monkeypatch.setattr(workspace, "MAX_BYTES", 100)
    ws.write("ok.txt", "x" * 100)
    _refused(lambda: ws.write("big.txt", "x" * 101), 413)
    (ws.root / "big.txt").write_text("x" * 101)
    _refused(lambda: ws.read("big.txt"), 413)
    _refused(lambda: ws.write("big.txt", "é" * 51, overwrite=True), 413)  # bytes, not characters


def test_write_is_atomic(ws, monkeypatch):
    ws.write("n.ipynb", "old")
    mtime = ws.read("n.ipynb")["mtime"]

    def crash(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(workspace.os, "replace", crash)
    with pytest.raises(OSError, match="disk full"):
        ws.write("n.ipynb", "new", mtime=mtime)
    monkeypatch.undo()
    assert ws.read("n.ipynb")["text"] == "old"
    assert sorted(p.name for p in ws.root.iterdir()) == ["n.ipynb"]  # no temporary file left


def test_a_file_changed_since_it_was_read_is_not_overwritten(ws):
    first = ws.write("n.ipynb", "v1")
    _refused(lambda: ws.write("n.ipynb", "v2"), 409, match="already exists")  # Save onto it needs a read
    r = ws.read("n.ipynb")
    assert r["mtime"] == first["mtime"]
    later = int(r["mtime"]) + 10**9
    os.utime(ws.root / "n.ipynb", ns=(later, later))  # someone else saved
    err = _refused(lambda: ws.write("n.ipynb", "mine", mtime=r["mtime"]), 409, match="changed since")
    assert err.extra == {"stale": True, "mtime": str(later)}
    after = ws.write("n.ipynb", "mine", mtime=err.extra["mtime"])
    assert ws.read("n.ipynb")["text"] == "mine" and after["mtime"] == ws.read("n.ipynb")["mtime"]
    ws.write("n.ipynb", "forced", overwrite=True)
    assert ws.read("n.ipynb")["text"] == "forced"


def test_delete_moves_to_the_trash_which_is_hidden(ws):
    ws.mkdir("proj")
    ws.write("proj/a.qasm", "OPENQASM 2.0;")
    ws.write("a.qasm", "one")
    out = ws.delete("a.qasm")
    assert out["trash"].startswith(".trash/") and (ws.root / out["trash"]).read_text() == "one"
    ws.write("a.qasm", "two")
    second = ws.delete("a.qasm")  # same name, same second: both kept
    assert second["trash"] != out["trash"] and (ws.root / second["trash"]).read_text() == "two"
    ws.delete("proj")
    assert ws.list()["entries"] == []
    _refused(lambda: ws.read(".trash/" + out["trash"].split("/")[1]), match="trash")
    _refused(lambda: ws.delete(""), match="cannot be deleted")
    _refused(lambda: ws.delete("gone.md"), 404)


def test_mkdir_rename_and_list(ws):
    ws.mkdir("a/b")
    _refused(lambda: ws.mkdir("a"), 409)
    ws.write("a/b/n.ipynb", "{}")
    ws.write("top.md", "x")
    _refused(lambda: ws.rename("top.md", "a/b/n.ipynb"), 409)
    _refused(lambda: ws.rename("a", "a/b/c"), match="into itself")
    _refused(lambda: ws.write("missing/x.md", "x"), 404)
    ws.rename("a/b", "c")
    listed = ws.list()["entries"]
    assert [(e["name"], e["type"]) for e in listed] == [("a", "dir"), ("c", "dir"), ("top.md", "file")]
    assert ws.list("c")["entries"][0]["path"] == "c/n.ipynb" and ws.list("c")["path"] == "c"


def test_copy_makes_a_sibling_copy_that_never_overwrites(ws):
    ws.mkdir("a")
    ws.write("a/n.ipynb", "{}")
    assert ws.copy("a/n.ipynb")["path"] == "a/n copy.ipynb"
    assert ws.read("a/n copy.ipynb")["text"] == "{}"
    assert ws.copy("a/n.ipynb")["path"] == "a/n copy 2.ipynb"
    assert ws.copy("a/n.ipynb", "b.ipynb")["path"] == "b.ipynb"
    _refused(lambda: ws.copy("a/n.ipynb", "b.ipynb"), 409)
    _refused(lambda: ws.copy("a"), match="folder")
    _refused(lambda: ws.copy("missing.md"), 404)


# -- over HTTP ------------------------------------------------------------------------------
@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(web_routes.workspace, "_workspace", Workspace(tmp_path / "ws"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _post(base, path, body, ctype="application/json"):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_the_routes_round_trip_and_keep_their_statuses(base):
    assert _post(base, "/api/fs/mkdir", {"path": "nb"})[0] == 200
    st, w = _post(base, "/api/fs/write", {"path": "nb/a.ipynb", "text": "{}"})
    assert st == 200 and w["path"] == "nb/a.ipynb"
    st, r = _post(base, "/api/fs/read", {"path": "nb/a.ipynb"})
    assert (st, r["text"], r["mtime"]) == (200, "{}", w["mtime"])
    # mtimes are strings: nanoseconds as a JSON number lose digits in a browser
    assert isinstance(r["mtime"], str) and int(r["mtime"]) > 2**53
    st, err = _post(base, "/api/fs/write", {"path": "nb/a.ipynb", "text": "x", "mtime": str(int(r["mtime"]) - 1)})
    assert st == 409 and err["stale"] and err["mtime"] == r["mtime"]
    assert _post(base, "/api/fs/read", {"path": "../etc/passwd"})[0] == 400
    assert _post(base, "/api/fs/write", {"path": "x.py", "text": ""})[0] == 415
    assert _post(base, "/api/fs/rename", {"path": "nb/a.ipynb", "to": "b.ipynb"})[0] == 200
    assert _post(base, "/api/fs/copy", {"path": "b.ipynb"})[1]["path"] == "b copy.ipynb"
    assert _post(base, "/api/fs/delete", {"path": "b.ipynb"})[0] == 200
    assert _post(base, "/api/fs/delete", {"path": "b copy.ipynb"})[0] == 200
    entries = _post(base, "/api/fs/list", {})[1]["entries"]
    assert [(e["path"], e["type"]) for e in entries] == [("nb", "dir")]


def test_a_form_post_from_another_site_cannot_write(base, tmp_path):
    # a page elsewhere can send text/plain or a form without a CORS preflight, but not JSON
    for ctype in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
        st, err = _post(base, "/api/fs/write", {"path": "pwn.md", "text": "x"}, ctype)
        assert st == 415
    assert not (tmp_path / "ws" / "pwn.md").exists()


def test_the_workspace_is_refused_off_this_machine(base, monkeypatch):
    monkeypatch.setattr(server.Handler, "_loopback", lambda self: False)
    st, err = _post(base, "/api/fs/list", {})
    assert st == 403 and "this is only served" in err["error"]


def test_main_creates_the_workspace(tmp_path, monkeypatch):
    root = tmp_path / "new" / "ws"

    class Stop(Exception):
        pass

    def no_serve(*a, **k):
        raise Stop

    monkeypatch.setattr(server, "ThreadingHTTPServer", no_serve)
    monkeypatch.setattr(web_routes.workspace, "_workspace", None)
    with pytest.raises(Stop):
        server.main(["--workspace", str(root), "--port", "0", "--device", "cpu"])
    assert root.is_dir() and web_routes.workspace.current().root == root.resolve()
