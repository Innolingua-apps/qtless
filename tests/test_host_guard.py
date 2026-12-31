"""The server answers only requests addressed to one of its own names: a page on a site
that re-points its hostname at 127.0.0.1 (DNS rebinding) is same-origin with this server, but its
requests still carry that site's name in Host."""

import http.client
import json
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest

from qtless import server, web_routes
from qtless.workspace import Workspace


@pytest.fixture
def port(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setattr(web_routes.workspace, "_workspace", Workspace(tmp_path / "ws"))
    monkeypatch.delenv("QTLESS_ALLOWED_HOSTS", raising=False)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()


def _status(port, path, host, method="POST", headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        hdrs = {"Host": host, "Content-Type": "application/json", **(headers or {})}
        conn.request(method, path, b"{}" if method == "POST" else None, hdrs)
        r = conn.getresponse()
        body = r.read()
        return r.status, body
    finally:
        conn.close()


@pytest.mark.parametrize("path,method", [("/api/fs/list", "POST"), ("/api/chat/list", "GET"),
                                         ("/api/runs", "POST"), ("/api/info", "GET"), ("/", "GET"),
                                         ("/ide", "GET")])
def test_a_foreign_host_is_refused_everywhere(port, path, method):
    status, body = _status(port, path, "evil.example", method)
    assert status == 403
    assert "QTLESS_ALLOWED_HOSTS" in json.loads(body)["error"]
    status, _ = _status(port, path, f"evil.example:{port}", method)
    assert status == 403


@pytest.mark.parametrize("host", ["localhost", "localhost:{p}", "127.0.0.1:{p}", "[::1]:{p}",
                                  "app.localhost:{p}", "100.100.1.1:8000", "192.168.1.5:{p}",
                                  "spark.tail1234.ts.net", "SPARK.tail1234.ts.net."])
def test_own_names_and_addresses_are_answered(port, host):
    status, _ = _status(port, "/api/fs/list", host.format(p=port))
    assert status == 200


def test_tailscale_serve_reaches_the_chat(port):
    status, _ = _status(port, "/api/chat/list", "spark.tail1234.ts.net", "GET",
                        headers={"Tailscale-User-Login": "a@x", "X-Forwarded-For": "100.100.1.2"})
    assert status == 200


def test_this_machines_hostname_and_the_allow_list(port, monkeypatch):
    assert _status(port, "/api/fs/list", f"{socket.gethostname()}:{port}")[0] == 200
    assert _status(port, "/api/fs/list", "qtless.lab.example")[0] == 403
    monkeypatch.setenv("QTLESS_ALLOWED_HOSTS", "qtless.lab.example, other.example")
    assert _status(port, "/api/fs/list", "qtless.lab.example:443")[0] == 200
    assert _status(port, "/api/fs/list", "Other.Example")[0] == 200
    assert _status(port, "/api/fs/list", "lab.example")[0] == 403


def _post(port, path, body, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        conn.request("POST", path, json.dumps(body).encode(),
                     {"Host": "localhost", "Content-Type": "application/json", **(headers or {})})
        r = conn.getresponse()
        return r.status, json.loads(r.read())
    finally:
        conn.close()


@pytest.mark.parametrize("path,extra", [("/api/run", {}),
                                        ("/api/sweep", {"param": "t", "points": 3})])
def test_recording_a_run_follows_the_rule_for_reading_runs(port, path, extra):
    """Running is open to the network the server listens on; writing the store is not, since
    /api/runs, which reads it back, answers only this machine and the tailnet."""
    body = {"qasm": "OPENQASM 3.0;\ninput angle t;\nqubit[1] q;\nrx(t) q[0];", "observable": "Z0",
            "device": "cpu", **extra}
    proxied = {"X-Forwarded-For": "10.0.0.2"}  # a request from elsewhere, as the guard sees it
    assert _post(port, path, body, proxied)[0] == 200
    for record in ({"record": True}, {"project": "p"}):
        status, out = _post(port, path, {**body, **record}, proxied)
        assert status == 403 and "without record" in out["error"], out
    status, out = _post(port, path, {**body, "record": True})
    assert status == 200 and out["run_id"], out


def test_the_observable_route_is_gone(port):
    assert _post(port, "/api/observable", {"observable": "Z0"})[0] == 404
