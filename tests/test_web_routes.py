"""The web server is HTTP plumbing (qtless.server: Handler, main, the route table) over
route modules, one per concern, whose Route entries say who may call them; the host and chat
rules are pure functions of a request's headers in qtless.httpsec."""
import re
import subprocess
import sys
from pathlib import Path

from qtless import httpsec, server
from qtless.web_routes import Route, ai, chat, runs, search, sim, workspace

ROOT = Path(__file__).resolve().parents[1]
MODULES = {sim: {"/api/info", "/api/examples", "/api/tutorials", "/api/example", "/api/parse", "/api/plan",
                 "/api/run", "/api/sweep", "/api/cancel"},
           chat: "/api/chat/", ai: "/api/ai/", runs: "/api/runs", workspace: "/api/fs/", search: "/api/search/"}
PRIVATE = ("/api/chat/", "/api/ai/", "/api/runs", "/api/fs/", "/api/search/")


def test_one_route_module_per_concern():
    for module, where in MODULES.items():
        assert module.ROUTES and all(isinstance(r, Route) for r in module.ROUTES.values()), module.__name__
        paths = {path for _, path in module.ROUTES}
        if isinstance(where, str):
            assert all(p.startswith(where) for p in paths), (module.__name__, paths)
        else:
            assert paths == where, module.__name__
    assert server.ROUTES == {k: v for m in MODULES for k, v in m.ROUTES.items()}
    assert '"qtless.web_routes"' in (ROOT / "pyproject.toml").read_text()


def test_the_server_keeps_the_plumbing_only():
    src = (ROOT / "qtless" / "server.py").read_text()
    assert not re.search(r"^def api_", src, re.M), "a route function in server.py"
    assert "CHAT_ROUTES" not in src and '"/api/fs/"' not in src, "a hand-kept list of private paths"
    assert {"Handler", "main", "ROUTES"} <= set(dir(server))


def test_the_server_imports_without_mcp():
    code = "import sys; sys.modules['mcp'] = None\nimport qtless.server\nfrom qtless.web_routes import chat\n" \
           "print(chat.api_chat_qasm({'circuit': 'OPENQASM 2.0; qreg q[1]; h q[0];'})['qasm'])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert out.returncode == 0 and out.stdout.startswith("OPENQASM"), out.stderr


def test_routes_say_who_may_call_them():
    for (method, path), route in server.ROUTES.items():
        if path.startswith(PRIVATE):
            assert route.private is True, (method, path)
        elif path in ("/api/run", "/api/sweep"):
            assert callable(route.private), path
        else:
            assert route.private is False, (method, path)
    refused = "the chat is only served to this machine and to your tailnet"
    recording = server.ROUTES[("POST", "/api/run")].private
    assert recording({"qasm": "x"}, refused) is None and recording("not a dict", refused) is None
    for body in ({"record": True}, {"project": "p"}):
        msg = recording(body, refused)
        assert msg.startswith("recording runs is only served") and "without record" in msg


def test_form_posts_are_refused_where_they_could_act():
    for (method, path), route in server.ROUTES.items():
        json_only = method == "POST" and path.startswith(("/api/fs/", "/api/ai/", "/api/search/"))
        assert bool(route.json_only) == json_only, (method, path)
        assert route.raw == (path in ("/api/chat/send", "/api/chat/attach")), (method, path)


def test_httpsec_decides_from_headers_alone(monkeypatch):
    for host in (None, "127.0.0.1:8000", "[::1]:8000", "localhost", "app.localhost:80", "box.tail1234.ts.net"):
        assert httpsec.host_refusal(host) is None, host
    assert "QTLESS_ALLOWED_HOSTS" in httpsec.host_refusal("evil.example:8000")
    monkeypatch.setenv("QTLESS_ALLOWED_HOSTS", "lab.example, other.example")
    assert httpsec.host_refusal("Lab.Example.") is None and "QTLESS_ALLOWED_HOSTS" in httpsec.host_refusal("example")
    here = dict(loopback=True, tailnet=False)
    assert httpsec.chat_refusal({}, **here) is None
    assert "this machine" in httpsec.chat_refusal({}, loopback=False, tailnet=False)
    assert httpsec.chat_refusal({}, loopback=False, tailnet=True) is None
    assert "this machine" in httpsec.chat_refusal({"X-Forwarded-For": "10.0.0.2"}, loopback=False, tailnet=True)
    assert "proxy" in httpsec.chat_refusal({"Forwarded": "for=10.0.0.2"}, **here)
    assert "funnel" in httpsec.chat_refusal({"Tailscale-Funnel-Request": "1"}, **here)
    assert httpsec.chat_refusal({"Tailscale-User-Login": "a@x", "X-Forwarded-For": "100.1.2.3"}, **here) is None
    monkeypatch.setenv("QTLESS_TAILNET_USERS", "b@x")
    assert "QTLESS_TAILNET_USERS" in httpsec.chat_refusal({"Tailscale-User-Login": "a@x"}, **here)
    assert httpsec.in_tailnet("100.100.1.2") and httpsec.in_tailnet("::ffff:100.100.1.2")
    assert not httpsec.in_tailnet("10.0.0.1") and not httpsec.in_tailnet("not an address")


def test_the_workspace_routes_own_the_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "_workspace", None)
    monkeypatch.setenv("QTLESS_WORKSPACE", str(tmp_path / "env"))
    assert workspace.current().root == (tmp_path / "env").resolve()
    assert workspace.use(str(tmp_path / "flag")).root == (tmp_path / "flag").resolve()
    assert workspace.current().root == (tmp_path / "flag").resolve()
