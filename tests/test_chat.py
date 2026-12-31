"""Conversations over the agent loop (a scripted provider here), progress and cancel."""
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import anyio
import pytest

import qtless as ql
from qtless import qasm, server, web_routes
from qtless.ai.fake import FakeProvider, reply, scripted
from qtless.chat import Chats
from qtless.store import Store


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


SWEEP = {"circuit": "OPENQASM 2.0; include \"qelib1.inc\"; qreg q[2]; rx(a) q[0]; ry(b) q[1];", "observable": "Z0",
         "axes": [{"param": "a", "start": 0, "stop": 3, "points": 12}, {"param": "b", "start": 0, "stop": 3,
                                                                          "points": 12}]}


def _slow():
    return {"circuit": qasm.dumps(ql.random_circuit(14, 400, seed=1)), "observable": "Z0", "method": "mps",
            "max_bond": 64, "device": "cpu", "project": "p", "timeout_s": 120}


def _wait(cond):
    t0 = time.time()
    while not cond():
        assert time.time() - t0 < 20
        time.sleep(0.02)


def test_a_turn_streams_tool_calls_and_progress_in_order(home):
    p = FakeProvider([reply("Sweeping.", [("sweep", {**SWEEP, "project": "ghz"})]), reply("Done.")])
    c = Chats(home, provider=p).new("ghz")
    events = list(c.send("sweep it"))
    kinds = [e["type"] for e in events]
    assert kinds[:3] == ["text_delta", "text_delta", "text"] and kinds[-1] == "done"
    call, result = kinds.index("tool_call"), kinds.index("tool_result")
    progress = [e for e in events if e["type"] == "progress"]
    assert call < kinds.index("progress") < result and progress[-1]["done"] == progress[-1]["total"]  # chunks of the 144 points
    assert events[call]["name"] == "sweep" and not events[result]["error"]
    assert events[-2] == {"type": "text", "text": "Done."} and events[-1]["turns"] == 2 and not events[-1]["stopped"]
    assert "'ghz'" in p.requests[0]["system"] and "usage" not in kinds
    s = Store(home)
    saved = [e["type"] for e in s.chat_turns(c.id)[0]["events"]]
    assert saved == ["text", "tool_call", "tool_result", "text", "done"]
    assert [m["role"] for m in s.chat_messages(c.id)] == ["user", "assistant", "user", "assistant"]
    assert [(r["provider"], r["input_tokens"]) for r in s.spend(c.id)] == [("fake", 100), ("fake", 100)]
    assert s.project("ghz")["runs"]  # the sweep was recorded in the chat's project


def test_the_next_turn_continues_the_stored_transcript_after_a_restart(home):
    c = Chats(home, provider=FakeProvider([reply("1")])).new("p")
    list(c.send("one"))
    p2 = FakeProvider([reply("2")])
    list(Chats(home, provider=p2).get(c.id).send("two"))
    first = Store(home).chat_messages(c.id)[:2]
    assert p2.requests[0]["messages"] == first + [{"role": "user", "content": [{"type": "text", "text": "two"}]}]


def test_cancel_stops_the_job_first_and_the_model_goes_on(home):
    c = Chats(home, provider=FakeProvider([reply("", [("run", _slow())]), reply("It was cancelled.")])).new("p")
    out = []
    t = threading.Thread(target=lambda: out.extend(c.send("go")))
    t.start()
    _wait(lambda: c.stop is not None and c.stop.job.running)
    assert c.cancel() == "job"
    t.join(30)
    res = next(e for e in out if e["type"] == "tool_result")
    assert res["error"] and res["text"].startswith("[cancelled]") and "stored as" in res["text"]
    assert out[-2]["text"] == "It was cancelled." and not out[-1]["stopped"]


def test_cancel_without_a_job_stops_the_turn(home):
    c = Chats(home, provider=FakeProvider([[{"type": "hang"}], reply("hi")])).new("p")
    out = []
    t = threading.Thread(target=lambda: out.extend(c.send("hello")))
    t.start()
    _wait(lambda: c.stop is not None)
    assert c.cancel() == "turn"
    t.join(10)
    assert out[-1]["type"] == "done" and out[-1]["stopped"] and c.cancel() == "nothing"
    assert [m["role"] for m in Store(home).chat_messages(c.id)] == ["user"]
    list(c.send("again"))  # two user messages in a row: the adapter merges them (Task 6)
    assert [m["role"] for m in Store(home).chat_messages(c.id)] == ["user", "user", "assistant"]


def test_stop_during_a_job_answers_every_tool_call(home):
    p = FakeProvider([reply("", [("run", _slow()), ("info", {})]), reply("next turn")])
    c = Chats(home, provider=p).new("p")
    out = []
    t = threading.Thread(target=lambda: out.extend(c.send("go")))
    t.start()
    _wait(lambda: c.stop is not None and c.stop.job.running)
    c.stop.turn.set()
    t.join(30)
    assert out[-1]["stopped"]
    last = Store(home).chat_messages(c.id)[-1]
    assert last["role"] == "user" and [b["is_error"] for b in last["content"]] == [True, True]
    list(c.send("and now?"))
    assert p.requests[1]["messages"][2] == last  # the next call is sent a complete transcript


def test_one_turn_at_a_time(home):
    c = Chats(home, provider=FakeProvider([[{"type": "hang"}]])).new("p")
    t = threading.Thread(target=lambda: list(c.send("first")))
    t.start()
    _wait(lambda: c.stop is not None)
    assert next(c.send("second"))["type"] == "error"
    c.cancel()
    t.join(10)


def test_a_model_no_provider_serves_ends_the_turn_cleanly(home):
    c = Chats(home).new("p", model="gpt-x")
    events = list(c.send("hi"))
    assert events[-2]["type"] == "error" and events[-2]["message"].startswith("[unknown_model]")
    assert events[-1]["type"] == "done" and not c.lock.locked()
    assert list(c.send("hi"))[-1]["type"] == "done"


def test_chats_must_live_where_the_tools_write(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path / "a"))
    with pytest.raises(ValueError, match="QTLESS_HOME"):
        Chats(tmp_path / "b")



def _post(base, path, body):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=30)


def test_http_chat_streams_server_sent_events(home, monkeypatch):
    monkeypatch.setenv("QTLESS_AI_FAKE", "ghz")
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        cid = json.load(_post(base, "/api/chat/new", {"project": "ghz"}))["id"]
        resp = _post(base, "/api/chat/send", {"id": cid, "message": "go"})
        assert resp.headers["Content-Type"] == "text/event-stream"
        events = [json.loads(line[6:]) for line in resp.read().decode().splitlines() if line.startswith("data: ")]
        assert events[-1]["type"] == "done" and "tool_call" in [e["type"] for e in events]
        assert json.load(_post(base, "/api/chat/cancel", {"id": cid})) == {"cancelled": "nothing"}
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/chat/send", {"id": "nope", "message": "x"})
        assert err.value.code == 404
    finally:
        srv.shutdown()


def test_loopback_addresses(monkeypatch):
    h = server.Handler.__new__(server.Handler)
    for host, ok in (("127.0.0.1", True), ("::1", True), ("192.168.1.5", False), ("::ffff:10.0.0.2", False)):
        h.client_address = (host, 1234)
        assert h._loopback() is ok


def test_http_project_list_and_summary(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(tmp_path))
    s = Store(tmp_path)
    s.create_project("vqe", "ground state")
    c = ql.Circuit(1).h(0)
    s.add_to_project("vqe", s.add_run(c, ql.simulate(c, "X0"), observable="X0"))
    s.project_note("vqe", "which ansatz?", kind="question", author="ai")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        projects = json.load(urllib.request.urlopen(base + "/api/chat/projects", timeout=10))["projects"]
        assert [(p["name"], p["runs"]) for p in projects] == [("vqe", 1)]
        summary = json.load(_post(base, "/api/chat/project", {"name": "vqe"}))
        assert summary["runs"] == 1 and summary["best"][0]["value"] == pytest.approx(1.0)
        assert [q["text"] for q in summary["open_questions"]] == ["which ansatz?"]
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/chat/project", {"name": "nope"})
        assert err.value.code == 404
    finally:
        srv.shutdown()


def test_http_data_views_come_from_the_store(tmp_path, monkeypatch):
    from qtless.mcp_server import server as mcp

    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(tmp_path))
    ring = {"family": "qaoa_maxcut", "graph": "ring", "n": 4, "layers": 1}
    cost = "Z0 Z1 + Z1 Z2 + Z2 Z3 + Z3 Z0"

    def call(name, args):
        out = anyio.run(mcp.call_tool, name, args)
        return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)

    sweep = call("sweep", {"circuit": ring, "observable": cost, "device": "cpu", "record": True,
                           "axes": [{"param": "gamma", "start": 0, "stop": 3.14159, "points": 41},
                                    {"param": "beta", "start": 0, "stop": 3.14159, "points": 41}]})
    assert sweep["values"] is None and len(json.dumps(sweep)) < 10_000  # the reply is a summary
    opt = call("optimize", {"circuit": ring, "observable": cost, "device": "cpu", "record": True,
                            "start": {"gamma": 0.3, "beta": 0.3}})
    shots = call("run", {"circuit": {"family": "ghz", "n": 3}, "shots": 500, "seed": 1, "record": True})
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        (v,) = json.load(_post(base, "/api/chat/data", {"run_id": sweep["run_id"]}))["views"]
        assert v["kind"] == "sweep" and len(v["values"]) == 41 and len(v["values"][0]) == 41
        assert min(min(row) for row in v["values"]) == pytest.approx(sweep["min"]["value"], abs=1e-6)
        (h,) = json.load(_post(base, "/api/chat/data", {"run_id": opt["run_id"]}))["views"]
        assert h["kind"] == "history" and h["values"][-1] == pytest.approx(opt["value"], abs=1e-9)
        (c,) = json.load(_post(base, "/api/chat/data", {"run_id": shots["run_id"]}))["views"]
        assert c["kind"] == "counts" and c["shots"] == 500 and {b for b, _ in c["counts"]} == {"000", "111"}
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/chat/data", {"run_id": "nope"})
        assert err.value.code == 404
    finally:
        srv.shutdown()


def test_chat_over_tailscale_serve_needs_a_tailnet_identity(monkeypatch):
    from email.message import Message

    def refusal(host, **headers):
        h = server.Handler.__new__(server.Handler)
        h.client_address = (host, 1234)
        h.headers = Message()
        for k, v in headers.items():
            h.headers[k.replace("_", "-")] = v
        return h._chat_refusal()

    monkeypatch.delenv("QTLESS_TAILNET_USERS", raising=False)
    assert refusal("127.0.0.1") is None  # this machine
    assert refusal("127.0.0.1", Tailscale_User_Login="a@x", X_Forwarded_For="100.100.1.2") is None
    assert "funnel" in refusal("127.0.0.1", Tailscale_Funnel_Request="?1", X_Forwarded_For="1.2.3.4")
    assert "proxy" in refusal("127.0.0.1", X_Forwarded_For="10.0.0.2")
    assert "only served" in refusal("100.100.1.2")  # a 100.x client to a non-tailnet address
    monkeypatch.setenv("QTLESS_TAILNET_USERS", "a@x, b@y")
    assert refusal("127.0.0.1", Tailscale_User_Login="b@y") is None
    assert "not in QTLESS_TAILNET_USERS" in refusal("127.0.0.1", Tailscale_User_Login="c@z")


def test_chat_to_tailnet_peers_on_the_tailnet_address():
    from email.message import Message

    class Sock:
        def __init__(self, local):
            self.local = local

        def getsockname(self):
            return (self.local, 8000)

    def refusal(client, local, **headers):
        h = server.Handler.__new__(server.Handler)
        h.client_address, h.connection, h.headers = (client, 1234), Sock(local), Message()
        for k, v in headers.items():
            h.headers[k.replace("_", "-")] = v
        return h._chat_refusal()

    assert refusal("100.100.1.2", "100.100.1.1") is None
    assert refusal("fd7a:115c:a1e0::1", "fd7a:115c:a1e0::2") is None
    assert "only served" in refusal("100.100.1.2", "192.168.1.5")
    assert "only served" in refusal("192.168.1.9", "100.100.1.1")
    assert refusal("100.100.1.2", "100.100.1.1", X_Forwarded_For="1.2.3.4") is not None


def test_the_editor_circuit_goes_in_front_when_it_changed(home):
    c = Chats(home, provider=scripted("echo")).new("editor")
    bell = "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n"

    def said(message, editor=None):
        return [e["text"] for e in c.send(message, editor) if e["type"] == "text"][0]

    first = said("what does this circuit make?", bell)
    assert first.startswith("[The person's circuit editor now holds:]\n```qasm\nOPENQASM 2.0;")
    assert first.endswith("cx q[0],q[1];\n```\n\nwhat does this circuit make?")
    assert said("and now?", bell) == "and now?"  # unchanged: not sent again
    assert said("from the chat page") == "from the chat page"
    assert said("cleared", "").startswith("[The person's circuit editor is now empty.]")
    big = said("huge", "x" * 30_000)
    assert "30000 characters" in big and "xxx" not in big


def test_http_tool_circuits_as_editor_qasm(home, monkeypatch):
    tmp_path = home
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    (tmp_path / "bell.json").write_text(json.dumps({"num_qubits": 2, "ops": [
        {"gate": "h", "qubits": [0]}, {"gate": "rzz", "qubits": [0, 1], "params": ["2*gamma"]}]}))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        def to_qasm(circuit):
            return json.load(_post(base, "/api/chat/qasm", {"circuit": circuit}))

        ghz = to_qasm({"family": "ghz", "n": 3})
        assert ghz["num_qubits"] == 3 and "cx q[1],q[2];" in ghz["qasm"]
        assert qasm.parse(ghz["qasm"]).num_qubits == 3
        stored = to_qasm({"path": "bell.json"})["qasm"]
        assert "rzz(2*gamma) q[0],q[1];" in stored
        assert to_qasm("OPENQASM 3.0;\nqubit[1] q;\nh q[0];\n")["qasm"].startswith("OPENQASM 3.0;")
        for bad in ({"path": "../outside.qasm"}, {"family": "nope"}):
            with pytest.raises(urllib.error.HTTPError) as err:
                to_qasm(bad)
            assert err.value.code == 400
    finally:
        srv.shutdown()


def test_attachments_go_in_front_of_the_message_and_are_saved(home):
    chats = Chats(home, provider=scripted("echo"))
    c = chats.new("files")
    bell = "OPENQASM 2.0;\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n"
    files = [{"name": "bell.qasm", "text": bell}, {"name": "../obs.json", "text": '{"observable": "Z0 Z1"}'}]
    events = list(c.send("run these", attachments=files))
    said = [e["text"] for e in events if e["type"] == "text"][0]
    assert said.startswith("[Attached file bell.qasm:]\n```qasm\nOPENQASM 2.0;")
    assert "[Attached file obs.json:]\n```json\n{\"observable\": \"Z0 Z1\"}\n```" in said  # a path is cut to its name
    assert said.endswith("```\n\nrun these")
    turn = chats.history(c.id)["turns"][0]
    assert turn["message"] == "run these"
    assert [e for e in turn["events"] if e["type"] == "attachment"] == [
        {"type": "attachment", "name": "bell.qasm", "bytes": len(bell)},
        {"type": "attachment", "name": "obs.json", "bytes": 23}]
    # a retry without files keeps the replaced turn's files
    said = [e["text"] for e in c.send("run these again", replace=True) if e["type"] == "text"][0]
    assert said.startswith("[Attached file bell.qasm:]") and said.endswith("run these again")
    # with the editor's circuit too, the editor comes first
    said = [e["text"] for e in c.send("and this", "OPENQASM 2.0;\n", attachments=files[:1]) if e["type"] == "text"][0]
    assert said.index("circuit editor now holds") < said.index("[Attached file bell.qasm:]") < said.index("and this")


@pytest.mark.parametrize("files, why", [
    ([{"name": f"f{k}.qasm", "text": "x"} for k in range(5)], "at most 4"),
    ([{"name": "big.qasm", "text": "x" * 100_001}], "100 kB"),
    ([{"name": "run.py", "text": "x"}], ".qasm, .json or .txt"),
    ([{"name": "a.qasm"}], "text"),
    ("bell.qasm", "a list"),
])
def test_attachment_limits(files, why):
    from qtless.chat import check_attachments

    with pytest.raises(ValueError, match=why.replace(".", r"\.")):
        check_attachments(files)


def test_http_send_refuses_bad_attachments_before_the_turn(home, monkeypatch):
    tmp_path = home
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/chat/send", {"message": "x", "attachments": [{"name": "a.exe", "text": "x"}]})
        assert err.value.code == 400
        assert Chats(tmp_path).list() == []  # no chat was created for it
    finally:
        srv.shutdown()


def _sse(resp):
    return [json.loads(line[6:]) for line in resp.read().decode().splitlines() if line.startswith("data: ")]


def test_a_turn_runs_in_its_own_thread_and_anyone_can_follow_it(home):
    chats = Chats(home, provider=scripted("steps"))
    c = chats.new("live")
    live = c.start("go")
    first = []
    for ev in live.follow():
        first.append(ev)
        if ev["type"] == "tool_call":
            break  # this follower goes away mid-turn
    assert c.lock.locked()  # the turn goes on without it
    late = list(c.live.follow())  # a later follower gets the turn from its start
    assert late[:len(first)] == first and late[-1]["type"] == "done" and not late[-1]["stopped"]
    assert [e["type"] for e in late].count("tool_result") == 3
    c.lock.acquire(timeout=5)  # released once the turn is saved
    c.lock.release()
    saved = chats.history(c.id)["turns"][0]["events"]
    assert saved[-1]["type"] == "done" and not any(e["type"] == "text_delta" for e in saved)
    # a second turn while one runs is refused without touching the running one's buffer
    running = c.start("again")
    busy = list(c.start("third").follow())
    assert busy == [{"type": "error", "message": "a turn is already running in this conversation"}]
    assert c.live is running and list(running.follow())[-1]["type"] == "done"


def test_http_a_page_that_goes_away_leaves_the_turn_running(home, monkeypatch):
    import socket

    monkeypatch.setenv("QTLESS_AI_FAKE", "steps")
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host, port = srv.server_address
    base = f"http://{host}:{port}"
    try:
        body = json.dumps({"message": "go", "project": "p"}).encode()
        s = socket.create_connection((host, port))
        s.sendall(f"POST /api/chat/send HTTP/1.1\r\nHost: {host}:{port}\r\nContent-Type: application/json\r\n"
                  f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
        head = ""
        while "data: " not in head or "\n\n" not in head[head.index("data: "):]:
            head += s.recv(4096).decode()
        cid = json.loads(head[head.index("data: ") + 6:].split("\n\n")[0])["id"]
        s.close()  # the page reloads
        h = json.load(_post(base, "/api/chat/history", {"id": cid}))
        assert h["running"] is True
        with pytest.raises(urllib.error.HTTPError) as err:  # a second message waits for the turn
            _post(base, "/api/chat/send", {"id": cid, "message": "more"})
        assert err.value.code == 409
        events = _sse(_post(base, "/api/chat/attach", {"id": cid}))
        assert events[-1]["type"] == "done" and not events[-1]["stopped"]
        assert [e["type"] for e in events].count("tool_result") == 3 and events[0]["type"] == "text_delta"
        h = json.load(_post(base, "/api/chat/history", {"id": cid}))
        assert h["running"] is False and h["turns"][0]["events"][-1]["type"] == "done"
        assert _sse(_post(base, "/api/chat/attach", {"id": cid})) == events  # just ended: still there
        other = json.load(_post(base, "/api/chat/new", {"project": "q"}))["id"]
        with pytest.raises(urllib.error.HTTPError) as err:  # no turn to attach to
            _post(base, "/api/chat/attach", {"id": other})
        assert err.value.code == 409
    finally:
        srv.shutdown()


def test_a_provider_that_crashes_reads_as_its_own_error(home):
    def boom(system, messages):
        raise RuntimeError("boom")

    events = list(Chats(home, provider=FakeProvider(brain=boom)).new("p").send("hi"))
    assert [e["message"] for e in events if e["type"] == "error"] == ["RuntimeError: boom"]


def _ai_toml(tmp_path, monkeypatch, text):
    f = tmp_path / "ai.toml"
    f.write_text(text)
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(f))


DEAR = '[prices]\n"claude-sonnet-5-5" = {input = 10000, output = 0}\n'  # the fake's 100 input tokens: $1


def test_each_call_is_priced_and_done_carries_the_turn_cost(home):
    c = Chats(home, provider=FakeProvider([reply("x", [("info", {})]), reply("Done.")])).new("p")
    events = list(c.send("hi"))
    rows = Store(home).spend(c.id)
    assert [r["usd"] for r in rows] == [pytest.approx(0.0004)] * 2  # 100 in at $2, 20 out at $10 per million
    assert events[-1]["cost_usd"] == pytest.approx(0.0008)


def test_a_cap_reached_mid_turn_refuses_the_next_call(home, monkeypatch):
    _ai_toml(home, monkeypatch, DEAR + "[budget]\ndaily = 1\n")
    p = FakeProvider([reply("x", [("info", {})]), reply("Done.")])
    c = Chats(home, provider=p).new("p")
    events = list(c.send("hi"))
    assert events[-2]["type"] == "error" and events[-2]["message"].startswith("[budget] daily cap of $1.00 reached\nNext: ")
    assert len(p.requests) == 1 and events[-1]["cost_usd"] == pytest.approx(1.0)
    s = Store(home)
    assert [m["role"] for m in s.chat_messages(c.id)] == ["user", "assistant", "user"]  # the tool call was answered
    assert len(s.spend(c.id)) == 1


def test_spend_past_a_cap_refuses_the_turn_before_any_call(home, monkeypatch):
    _ai_toml(home, monkeypatch, "[budget]\nmonthly = 3\n")
    Store(home).add_spend(None, None, "anthropic", "claude-opus-5-5", {"input_tokens": 1}, 3.0)
    p = FakeProvider([reply("x")])
    c = Chats(home, provider=p).new("p")
    events = list(c.send("hi"))
    assert events[-2]["message"].startswith("[budget] monthly cap of $3.00 reached")
    assert p.requests == [] and Store(home).spend(c.id) == [] and events[-1]["cost_usd"] is None


def test_a_model_without_a_price_records_tokens_and_no_cost(home, monkeypatch):
    _ai_toml(home, monkeypatch, "[budget]\ndaily = 0.0001\n[[provider]]\nname = \"local\"\nkind = \"openai\"\n"
                                'base_url = "http://127.0.0.1:1/v1"\nmodels = ["local-coder"]\n')
    c = Chats(home, provider=FakeProvider([reply("a"), reply("b")])).new("p", model="local-coder")
    first = list(c.send("hi"))
    assert first[-1]["cost_usd"] is None and Store(home).spend(c.id)[0]["usd"] is None
    assert list(c.send("again"))[-1]["type"] == "done"  # unpriced calls count nothing against the cap
    assert len(Store(home).spend(c.id)) == 2


def test_an_ai_toml_that_does_not_parse_refuses_the_turn(home, monkeypatch):
    _ai_toml(home, monkeypatch, "[budget]\ndaly = 5\n")
    p = FakeProvider([reply("x")])
    events = list(Chats(home, provider=p).new("p").send("hi"))
    assert events[-2]["type"] == "error" and events[-2]["message"].startswith("[config] ai.toml: [budget] has daly")
    assert p.requests == []


def test_http_ai_spend_reports_totals_caps_and_tables(home, monkeypatch):
    _ai_toml(home, monkeypatch, "[budget]\ndaily = 5\n")
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    s = Store(home)
    s.create_project("p")
    s.create_chat("c", "p", "Ghz talk", "sonnet")
    s.add_spend("c", 1, "anthropic", "claude-sonnet-5-5", {"input_tokens": 100}, 0.25)
    s.add_spend("c", 1, "local", "local-coder", {"input_tokens": 7}, None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        out = json.load(urllib.request.urlopen(base + "/api/ai/spend", timeout=10))
        assert (out["today"], out["month"], out["unknown"]) == (0.25, 0.25, 1)
        assert out["caps"] == {"daily": 5.0, "monthly": None} and out["config_error"] is None
        assert [r["key"] for r in out["by_model"]] == ["claude-sonnet-5-5", "local-coder"]
        assert out["by_chat"][0]["title"] == "Ghz talk" and len(out["by_day"]) == 1
        light = json.load(urllib.request.urlopen(base + "/api/ai/spend?totals=1", timeout=10))
        assert light == {k: out[k] for k in ("today", "month", "unknown", "caps", "config_error")}
        _ai_toml(home, monkeypatch, "[budget\n")
        bad = json.load(urllib.request.urlopen(base + "/api/ai/spend", timeout=10))
        assert bad["config_error"].startswith("[config] ai.toml") and bad["today"] == 0.25
        monkeypatch.setattr(server.Handler, "_chat_refusal", lambda self: "the chat is for this machine only")
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(base + "/api/ai/spend", timeout=10)
        assert err.value.code == 403
    finally:
        srv.shutdown()


def test_spend_by_another_chat_during_a_turn_counts_against_the_cap(home, monkeypatch):
    _ai_toml(home, monkeypatch, "[budget]\ndaily = 1\n")

    def first(system, messages):  # meanwhile another chat spends the day's dollar
        Store(home).add_spend("other", 1, "anthropic", "claude-opus-5-5", {"input_tokens": 1}, 1.0)
        return reply("x", [("info", {})])

    p = FakeProvider([first, reply("Done.")])
    events = list(Chats(home, provider=p).new("p").send("hi"))
    assert len(p.requests) == 1 and events[-2]["message"].startswith("[budget] daily cap of $1.00 reached")


def test_a_new_chat_takes_the_default_model_and_effort_from_ai_toml(home, monkeypatch):
    _ai_toml(home, monkeypatch, 'default = "haiku"\neffort = "high"\n')
    p = FakeProvider([reply("ok")])
    c = Chats(home, provider=p).new("p")
    list(c.send("hi"))
    assert Store(home).chat(c.id)["model"] == "anthropic:claude-haiku-5-5"
    assert (p.requests[0]["settings"].model, p.requests[0]["settings"].effort) == ("claude-haiku-5-5", "high")


def test_a_send_with_another_model_switches_the_chat(home):
    p = FakeProvider([reply("1"), reply("2")])
    c = Chats(home, provider=p).new("p")
    list(c.send("hi"))
    list(c.send("again", model="opus"))
    assert [r["settings"].model for r in p.requests] == ["claude-sonnet-5-5", "claude-opus-5-5"]
    assert Store(home).chat(c.id)["model"] == "anthropic:claude-opus-5-5"


def test_a_send_with_a_model_no_provider_lists_changes_nothing(home):
    p = FakeProvider([reply("1")])
    c = Chats(home, provider=p).new("p")
    events = list(c.send("hi", model="gpt-x"))
    assert events[0]["type"] == "error" and events[0]["message"].startswith("[unknown_model]")
    assert not p.requests and Store(home).chat(c.id)["model"] == "anthropic:claude-sonnet-5-5"


def test_the_budget_message_points_at_settings(home, monkeypatch):
    _ai_toml(home, monkeypatch, DEAR + "[budget]\ndaily = 1\n")
    c = Chats(home, provider=FakeProvider([reply("x", [("info", {})]), reply("Done.")])).new("p")
    msg = [e for e in c.send("hi") if e["type"] == "error"][0]["message"]
    assert "Next: raise it in AI → Settings (or " in msg and str(home / "ai.toml") in msg


def test_http_new_and_send_use_the_configured_model(home, monkeypatch):
    _ai_toml(home, monkeypatch, 'default = "haiku"\n')
    monkeypatch.setenv("QTLESS_AI_FAKE", "echo")
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        cid = json.load(_post(base, "/api/chat/new", {"project": "m"}))["id"]
        assert Store(home).chat(cid)["model"] == "anthropic:claude-haiku-5-5"
        _post(base, "/api/chat/send", {"id": cid, "message": "go", "model": "claude-opus-5-5"}).read()
        assert Store(home).chat(cid)["model"] == "anthropic:claude-opus-5-5"
        sent = [json.loads(x[6:]) for x in _post(base, "/api/chat/send", {"message": "new"}).read().decode().splitlines()
                if x.startswith("data: ")]
        assert Store(home).chat(sent[0]["id"])["model"] == "anthropic:claude-haiku-5-5"
    finally:
        srv.shutdown()


def _get(base, path):
    return json.load(urllib.request.urlopen(base + path, timeout=30))


def test_http_ai_providers_and_settings(home, monkeypatch):
    _ai_toml(home, monkeypatch, '[[provider]]\nname = "anthropic"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5", '
                                '"claude-opus-5-5"]\n[[provider]]\nname = "local"\nkind = "openai"\n'
                                'base_url = "http://user:tok-SECRET@127.0.0.1:1/v1"\nkey_env = "LOCAL_KEY"\nmodels = ["local-coder"]\n')
    secret = "sk-ant-test-SENTINEL-42"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    monkeypatch.setenv("LOCAL_KEY", secret)
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        got = urllib.request.urlopen(base + "/api/ai/providers", timeout=30).read().decode()
        assert secret not in got and "tok-SECRET" not in got and "http://127.0.0.1:1/v1" in got
        got = json.loads(got)
        assert (got["default"], got["effort"], got["budget"], got["config_error"]) == (
            "anthropic:claude-sonnet-5-5", "medium", {"daily": None, "monthly": None}, None)
        a, local = got["providers"]
        assert a["usable"] and a["key"] == {"found": True, "source": "ANTHROPIC_API_KEY", "how": a["key"]["how"]}
        assert local["usable"] and local["why"] is None and local["key"]["source"] == "LOCAL_KEY"
        assert got["efforts"][0] == "low" and got["path"] == str(home / "ai.toml")
        assert got["default_model"] == "claude-sonnet-5-5"
        saved = json.load(_post(base, "/api/ai/settings", {"default": "opus", "daily": 7}))
        assert (saved["default"], saved["budget"]["daily"]) == ("opus", 7.0) and (home / "ai.toml.bak").exists()
        for body, code in (({"daily": -1}, 400), ({"api_key": secret}, 400), ({"effort": "turbo"}, 400)):
            with pytest.raises(urllib.error.HTTPError) as err:
                _post(base, "/api/ai/settings", body)
            assert err.value.code == code and secret not in err.value.read().decode()
        form = urllib.request.Request(base + "/api/ai/settings", b"daily=1",
                                      {"Content-Type": "application/x-www-form-urlencoded"})
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(form, timeout=30)
        assert err.value.code == 415
        (home / "ai.toml").write_text("[budget\n")
        broken = _get(base, "/api/ai/providers")
        assert broken["config_error"].startswith("[config]") and broken["providers"] == []  # none, not the built-in
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/ai/settings", {"effort": "low"})
        assert err.value.code == 409 and (home / "ai.toml").read_text() == "[budget\n"
    finally:
        srv.shutdown()


TWO = ('[[provider]]\nname = "work"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\nworkspace_id = "w1"\n'
       '[[provider]]\nname = "personal"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\nworkspace_id = "w2"\n')


def test_a_chat_keeps_the_provider_it_was_given(home, monkeypatch):
    from qtless.ai import providers
    from qtless.ai.config import load_config

    _ai_toml(home, monkeypatch, 'default = "personal:claude-sonnet-5-5"\n' + TWO)
    p = FakeProvider([reply("1"), reply("2")])
    c = Chats(home, provider=p).new("p")
    assert Store(home).chat(c.id)["model"] == "personal:claude-sonnet-5-5"
    list(c.send("hi"))
    list(c.send("again", model="work:claude-sonnet-5-5"))
    assert Store(home).chat(c.id)["model"] == "work:claude-sonnet-5-5"
    assert [r["settings"].model for r in p.requests] == ["claude-sonnet-5-5"] * 2
    run = providers.for_model(Store(home).chat(c.id)["model"], load_config())
    assert run.client.default_headers["anthropic-workspace-id"] == "w1"


class _Closing(FakeProvider):
    closed = 0

    async def aclose(self):
        type(self).closed += 1


def test_a_provider_the_turn_made_is_closed_at_its_end(home, monkeypatch):
    import qtless.chat as chat_mod

    monkeypatch.setattr(chat_mod, "for_model", lambda model, cfg=None: _Closing([reply("hi")]))
    _Closing.closed = 0
    list(Chats(home).new("p").send("hello"))
    assert _Closing.closed == 1
    list(Chats(home, provider=_Closing([reply("hi")])).new("p").send("hello"))  # given, not made: left open
    assert _Closing.closed == 1


def test_a_caller_that_stops_reading_stops_the_turn_first(home):
    c = Chats(home, provider=FakeProvider([[{"type": "text_delta", "text": "a"}, {"type": "hang"}]])).new("p")
    gen = c.send("hello")
    assert next(e for e in gen if e["type"] == "text_delta")
    gen.close()
    assert not c.lock.locked()
    assert not [t for t in threading.enumerate() if t.name == f"loop-{c.id[:8]}" and t.is_alive()]


KEY = "sk-ant-api03-" + "x" * 40  # a key pasted where a model name goes


def test_a_pasted_key_is_neither_echoed_nor_stored(home, monkeypatch):
    _ai_toml(home, monkeypatch, "")
    c = Chats(home, provider=FakeProvider([reply("hi")])).new("p", model=KEY)
    assert c.model == "anthropic:claude-sonnet-5-5" and KEY not in json.dumps(Store(home).chats())
    errs = [e["message"] for e in c.send("hello", model=KEY) if e["type"] == "error"]
    assert errs and "sk-ant" not in errs[0] and "looks like an API key" in errs[0]
    long = "m" * 300
    errs = [e["message"] for e in c.send("hello", model=long + " x") if e["type"] == "error"]
    assert errs and long not in errs[0]  # shortened


def test_a_failed_retry_keeps_the_chat_on_its_model(home, monkeypatch):
    _ai_toml(home, monkeypatch, "")
    c = Chats(home, provider=FakeProvider([reply("hi")])).new("p")
    errs = [e["message"] for e in c.send("again", replace=True, model="opus") if e["type"] == "error"]
    assert errs and c.model == "anthropic:claude-sonnet-5-5"
    assert Store(home).chat(c.id)["model"] == "anthropic:claude-sonnet-5-5"


def test_http_ai_key_is_saved_but_never_read_back(home, monkeypatch):
    _ai_toml(home, monkeypatch, '[[provider]]\nname = "anthropic"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\n')
    keyfile = home / "ai-keys.json"
    monkeypatch.setenv("QTLESS_AI_KEYS", str(keyfile))
    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("HOME", str(home))
    secret = "sk-ant-typed-SENTINEL-0123456789"
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        r = _post(base, "/api/ai/key", {"provider": "anthropic", "key": secret}).read().decode()
        assert secret not in r and json.loads(r)["providers"][0]["key"]["source"] == "saved in Settings"
        assert secret in keyfile.read_text()
        got = urllib.request.urlopen(base + "/api/ai/providers", timeout=30).read().decode()
        assert secret not in got and json.loads(got)["providers"][0]["key"]["found"]
        for body in ({"provider": "nobody", "key": secret}, {"provider": "anthropic", "key": secret + " x"},
                     {"provider": "anthropic"}, {"key": secret}):
            with pytest.raises(urllib.error.HTTPError) as err:
                _post(base, "/api/ai/key", body)
            assert err.value.code == 400 and secret not in err.value.read().decode()
        cleared = json.load(_post(base, "/api/ai/key", {"provider": "anthropic", "key": ""}))
        assert not cleared["providers"][0]["key"]["found"] and secret not in keyfile.read_text()
        form = urllib.request.Request(base + "/api/ai/key", b"provider=anthropic",
                                      {"Content-Type": "application/x-www-form-urlencoded"})
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(form, timeout=30)
        assert err.value.code == 415
    finally:
        srv.shutdown()


def test_http_ai_test_records_a_pass_and_its_spend(home, monkeypatch):
    from qtless.ai import verified
    from qtless.ai.config import load_config

    _ai_toml(home, monkeypatch, '[[provider]]\nname = "anthropic"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\n')
    monkeypatch.setenv("QTLESS_AI_FAKE", "echo")  # answers in words: no_tools
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    p = load_config().providers[0]
    try:
        res = json.load(_post(base, "/api/ai/test", {"provider": "anthropic"}))
        assert not res["ok"] and res["error"].startswith("[no_tools]") and not verified.is_verified(p)
        monkeypatch.setenv("QTLESS_AI_FAKE", "probe")
        res = json.load(_post(base, "/api/ai/test", {"provider": "anthropic"}))
        assert res["ok"] and res["model"] == "claude-sonnet-5-5" and verified.is_verified(p)
        assert [r["model"] for r in Store(home).spend()] == ["claude-sonnet-5-5"] * 2  # both turns are spend
        for body in ({"provider": "nobody"}, {}, {"provider": "anthropic", "model": ""}):
            with pytest.raises(urllib.error.HTTPError) as err:
                _post(base, "/api/ai/test", body)
            assert err.value.code == 400
    finally:
        srv.shutdown()


def test_http_ai_test_refuses_the_turn_at_a_cap(home, monkeypatch):
    _ai_toml(home, monkeypatch, '[budget]\ndaily = 0\n[[provider]]\nname = "anthropic"\nkind = "anthropic"\n'
                                'models = ["claude-sonnet-5-5"]\n')
    monkeypatch.setenv("QTLESS_AI_FAKE", "probe")
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        res = json.load(_post(base, "/api/ai/test", {"provider": "anthropic"}))
        assert res["error"].startswith("[capped] daily cap") and Store(home).spend() == []
    finally:
        srv.shutdown()


def test_http_ai_settings_edits_providers_and_shows_what_round_trips(home, monkeypatch):
    _ai_toml(home, monkeypatch, '[[provider]]\nname = "local"\nkind = "openai"\nbase_url = "http://u:pw@h:1/v1"\n'
                                'key_env = ""\ncontext = 32000\nmodels = ["m"]\n')
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        view = json.load(urllib.request.urlopen(base + "/api/ai/providers"))
        shown = view["providers"][0]
        assert shown["base_url"] == "http://h:1/v1" and shown["key_env"] == "" and shown["context"] == 32000
        entry = {k: shown[k] for k in ("name", "kind", "models", "base_url", "key_env", "workspace_id", "context")}
        res = json.load(_post(base, "/api/ai/settings", {"providers": [{**entry, "was": "local", "models": ["m", "n"]}]}))
        assert res["providers"][0]["models"] == ["m", "n"] and "pw" not in json.dumps(res)
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/ai/settings", {"providers": [{**entry, "kind": "bedrock"}]})
        assert err.value.code == 400 and json.load(err.value)["error"].startswith("[settings] providers:")
    finally:
        srv.shutdown()


def test_http_ai_test_fetches_the_models_of_a_provider_not_yet_saved(home, monkeypatch):
    from http.server import BaseHTTPRequestHandler

    seen = []

    class Models(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("Authorization")))
            body = json.dumps({"object": "list", "data": [{"id": "a-model", "object": "model", "created": 0,
                                                           "owned_by": "x"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    stub = ThreadingHTTPServer(("127.0.0.1", 0), Models)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    _ai_toml(home, monkeypatch, '[[provider]]\nname = "anthropic"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\n')
    monkeypatch.delenv("QTLESS_AI_FAKE", raising=False)
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    entry = {"name": "new", "kind": "openai", "base_url": f"http://127.0.0.1:{stub.server_address[1]}/v1",
             "models": ["placeholder"]}
    try:
        res = json.load(_post(base, "/api/ai/test", {"entry": entry, "key": "sk-typed-0123456789"}))
        assert res["ok"] and res["models"] == ["a-model"] and seen == [("/v1/models", "Bearer sk-typed-0123456789")]
        from qtless.ai import keys
        assert keys.stored_key("new") is None and not Store(home).spend()  # the key is used once; no turn ran
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(base, "/api/ai/test", {"entry": {**entry, "base_url": None}})
        assert err.value.code == 400 and "base_url" in json.load(err.value)["error"]
    finally:
        srv.shutdown()
        stub.shutdown()


def test_http_providers_report_verified_and_ready(home, monkeypatch):
    from qtless.ai import verified
    from qtless.ai.config import load_config

    for v in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        got = _get(base, "/api/ai/providers")  # no ai.toml, no keys: the server runs, nothing is set up
        assert got["ready"] is False and [p["verified"] for p in got["providers"]] == [False]
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-0123456789")
        verified.record(load_config().providers[0], "claude-sonnet-5-5")
        got = _get(base, "/api/ai/providers")
        assert got["ready"] is True and got["providers"][0]["verified"] is True
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-other-0123456789")  # a changed key un-verifies
        got = _get(base, "/api/ai/providers")
        assert got["ready"] is False and got["providers"][0]["verified"] is False
    finally:
        srv.shutdown()
