"""Conversations saved in the store, reopened after a restart, renamed and deleted."""
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from qtless import server, store, web_routes
from qtless.ai.fake import scripted
from qtless.chat import Chats, slug, title_from
from qtless.store import Store


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


def test_chat_tables(tmp_path):
    s = Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION >= 6
    s.create_project("p")
    s.create_chat("c1", "p", "First", "sonnet")
    t1 = s.start_turn("c1", "hello")
    s.add_chat_event("c1", t1, {"type": "text", "text": "hi"})
    s.add_chat_event("c1", t1, {"type": "done"})
    t2 = s.start_turn("c1", "again")
    assert (t1, t2) == (1, 2)
    turns = s.chat_turns("c1")
    assert [t["message"] for t in turns] == ["hello", "again"]
    assert [e["type"] for e in turns[0]["events"]] == ["text", "done"] and "session_before" not in turns[1]
    assert "session_id" not in s.chat("c1") and s.chats()[0]["project"] == "p"
    with pytest.raises(ValueError):
        s.update_chat("c1", project_id=2)
    s.delete_chat("c1")
    assert s.chats() == [] and s.projects()[0]["name"] == "p"
    with pytest.raises(KeyError):
        s.chat_turns("c1")


def test_titles_and_project_names():
    assert title_from("  What does\nthis do?") == "What does"
    assert title_from("x" * 80).endswith("…") and len(title_from("x" * 80)) == 60
    assert title_from("") == "New chat"
    assert slug("Build a GHZ state, then CHSH!") == "build-a-ghz-state-then-chsh" and slug("???") == "chat"


def test_a_chat_is_saved_and_resumes_after_a_restart(home):
    chats = Chats(home, provider=scripted("ghz"))
    c = chats.new(first_message="Build a GHZ state")
    assert (c.title, c.project) == ("Build a GHZ state", "build-a-ghz-state")
    assert chats.new(first_message="Build a GHZ state").project == "build-a-ghz-state-2"
    list(c.send("Build a GHZ state", editor="qreg q[1];\nh q[0];"))

    restarted = Chats(home, provider=scripted("memory"))  # a new server process: nothing in memory
    h = restarted.history(c.id)
    assert h["chat"]["title"] == "Build a GHZ state" and "session_id" not in h["chat"]
    (turn,) = h["turns"]
    kinds = [e["type"] for e in turn["events"]]
    assert kinds[0] == "editor" and turn["events"][0]["lines"] == 2
    assert "tool_call" in kinds and "tool_result" in kinds and kinds[-1] == "done" and "progress" not in kinds and "text_delta" not in kinds
    again = [e for e in restarted.get(c.id).send("and now?") if e["type"] == "text"]
    assert again[0]["text"] == "seen: Build a GHZ state | and now?"  # the stored transcript was continued
    assert [t["message"] for t in restarted.history(c.id)["turns"]] == ["Build a GHZ state", "and now?"]
    assert restarted.list()[0]["id"] == c.id  # most recently active first


def test_rename_and_delete(home):
    chats = Chats(home)
    c = chats.new(project="mine", title="Old")
    assert chats.rename(c.id, "  New   name ") == {"id": c.id, "title": "New name"}
    assert Chats(home).get(c.id).title == "New name"
    with pytest.raises(ValueError):
        chats.rename(c.id, "   ")
    c.lock.acquire()
    with pytest.raises(ValueError, match="turn running"):
        chats.delete(c.id)
    c.lock.release()
    chats.delete(c.id)
    with pytest.raises(KeyError):
        chats.get(c.id)
    assert [p["name"] for p in Store(home).projects()] == ["mine"]


def _post(base, path, body):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=30)


def test_http_chat_lifecycle(home, monkeypatch):
    monkeypatch.setenv("QTLESS_AI_FAKE", "ghz")
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        resp = _post(base, "/api/chat/send", {"message": "Check CHSH for a Bell pair", "model": "haiku"})
        events = [json.loads(x[6:]) for x in resp.read().decode().splitlines() if x.startswith("data: ")]
        first = events[0]
        assert first["type"] == "chat" and first["title"] == "Check CHSH for a Bell pair"
        assert first["project"] == "check-chsh-for-a-bell-pair" and events[-1]["type"] == "done"
        cid = first["id"]
        listed = json.load(urllib.request.urlopen(base + "/api/chat/list", timeout=10))["chats"]
        assert [(c["id"], c["model"]) for c in listed] == [(cid, "anthropic:claude-haiku-5-5")]
        h = json.load(_post(base, "/api/chat/history", {"id": cid}))
        assert h["turns"][0]["message"] == "Check CHSH for a Bell pair"
        assert json.load(_post(base, "/api/chat/rename", {"id": cid, "title": "CHSH"}))["title"] == "CHSH"
        assert json.load(_post(base, "/api/chat/delete", {"id": cid})) == {"deleted": cid}
        for path in ("/api/chat/history", "/api/chat/delete"):
            with pytest.raises(urllib.error.HTTPError) as err:
                _post(base, path, {"id": cid})
            assert err.value.code == 404
    finally:
        srv.shutdown()


def test_a_new_store_opened_from_many_threads_at_once(tmp_path):
    """The web page's first requests open a new store together; each must see one schema."""
    errors, barrier = [], threading.Barrier(8)

    def open_and_write(k):
        try:
            barrier.wait()
            s = Store(tmp_path)
            s.create_project(f"p{k}")
            s.close()
        except Exception as e:  # noqa: BLE001 - collected for the assert
            errors.append(repr(e))

    threads = [threading.Thread(target=open_and_write, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    s = Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION and len(s.projects()) == 8


def _reply(events):
    return [e["text"] for e in events if e["type"] == "text"][-1]


def test_retry_and_edit_continue_from_before_the_last_turn(home):
    chats = Chats(home, provider=scripted("memory"))
    c = chats.new(project="branch")
    assert _reply(c.send("one")) == "seen: one"
    assert _reply(c.send("two")) == "seen: one | two"
    assert _reply(c.send("three, edited", replace=True)) == "seen: one | three, edited"  # no "two"
    assert _reply(c.send("three, edited", replace=True)) == "seen: one | three, edited"  # a retry
    assert _reply(c.send("four")) == "seen: one | three, edited | four"
    assert [t["message"] for t in chats.history(c.id)["turns"]] == ["one", "three, edited", "four"]
    every = Store(home).chat_turns(c.id, include_superseded=True)
    assert [(t["message"], t["superseded_at"] is not None) for t in every] == [
        ("one", False), ("two", True), ("three, edited", True), ("three, edited", False), ("four", False)]
    s = Store(home)
    assert s.conn.execute("SELECT COUNT(*) FROM chat_messages WHERE chat_id = ?", (c.id,)).fetchone()[0] == 10
    assert len(s.chat_messages(c.id)) == 6  # the replaced turns' messages stay, outside the transcript


def test_replacing_the_first_turn_and_an_empty_chat(home):
    c = Chats(home, provider=scripted("memory")).new(project="first")
    assert _reply(c.send("hello")) == "seen: hello"
    assert _reply(c.send("hi instead", replace=True)) == "seen: hi instead"
    c2 = Chats(home, provider=scripted("memory")).new(project="empty")
    assert [e["message"] for e in c2.send("x", replace=True) if e["type"] == "error"] == [
        "this conversation has no turn to replace"]


def test_http_replace(home, monkeypatch):
    monkeypatch.setenv("QTLESS_AI_FAKE", "memory")
    monkeypatch.setattr(web_routes.chat, "_chats", Chats(home))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def send(body):
        lines = _post(base, "/api/chat/send", body).read().decode().splitlines()
        return [json.loads(x[6:]) for x in lines if x.startswith("data: ")]

    try:
        first = send({"message": "a", "replace": True})  # creating a chat never replaces
        cid = first[0]["id"]
        assert _reply(first) == "seen: a"
        send({"id": cid, "message": "b"})
        assert _reply(send({"id": cid, "message": "c", "replace": True})) == "seen: a | c"
    finally:
        srv.shutdown()


def test_schema_8_empties_the_cli_chats_and_adds_transcript_and_spend(tmp_path):
    import sqlite3

    conn = sqlite3.connect(tmp_path / "store.sqlite", isolation_level=None)
    for k in range(7):
        for stmt in store._statements(store.MIGRATIONS[k]):
            conn.execute(stmt)
    conn.execute("PRAGMA user_version = 7")
    conn.execute("INSERT INTO projects (name, goal, created_at) VALUES ('p', '', 'x')")
    conn.execute("INSERT INTO chats VALUES ('c', 1, 't', 'sonnet', 'sess', 'x', 'x')")
    conn.execute("INSERT INTO chat_turns VALUES ('c', 1, 'hi', NULL, NULL, 'x')")
    conn.close()
    s = Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION >= 8
    assert s.chats() == [] and [p["name"] for p in s.projects()] == ["p"]
    assert s.chat_messages("c") == [] and s.spend() == []


def test_the_transcript_is_the_current_turns_messages_in_order(tmp_path):
    s = Store(tmp_path)
    s.create_project("p")
    s.create_chat("c", "p", "t", "sonnet")
    t1 = s.start_turn("c", "one")
    s.add_chat_message("c", t1, "user", [{"type": "text", "text": "one"}])
    s.add_chat_message("c", t1, "assistant", [{"type": "text", "text": "1"}], "claude-sonnet-5-5")
    t2 = s.start_turn("c", "two")
    s.add_chat_message("c", t2, "user", [{"type": "text", "text": "two"}])
    s.supersede_last_turn("c")
    t3 = s.start_turn("c", "two, edited")
    s.add_chat_message("c", t3, "user", [{"type": "text", "text": "two, edited"}])
    assert [m["content"][0]["text"] for m in s.chat_messages("c")] == ["one", "1", "two, edited"]
    assert [m["role"] for m in s.chat_messages("c")] == ["user", "assistant", "user"]
    assert s.conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 4  # the replaced one stays


def test_spend_rows_outlive_their_chat(tmp_path):
    s = Store(tmp_path)
    s.create_project("p")
    s.create_chat("c", "p", "t", "sonnet")
    t = s.start_turn("c", "hi")
    s.add_chat_message("c", t, "user", [{"type": "text", "text": "hi"}])
    s.add_spend("c", t, "anthropic", "claude-sonnet-5-5",
                {"input_tokens": 1200, "output_tokens": 85, "cache_read_tokens": 0, "cache_write_tokens": 900})
    s.delete_chat("c")
    (row,) = s.spend()
    assert (row["chat_id"], row["turn"], row["model"], row["input_tokens"], row["cache_write_tokens"], row["usd"]) == (
        "c", 1, "claude-sonnet-5-5", 1200, 900, None)
    assert s.conn.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 0


def _spend_at(s, at, usd, chat="c", model="claude-sonnet-5-5", tokens=10):
    s.add_spend(chat, 1, "anthropic", model, {"input_tokens": tokens, "output_tokens": 1}, usd)
    s.conn.execute("UPDATE spend SET at = ? WHERE id = (SELECT max(id) FROM spend)", (at,))


def test_spend_totals_split_at_the_day_and_month_starts(tmp_path):
    s = Store(tmp_path)
    day, month = "2026-10-11T04:00:00.000000+00:00", "2026-10-01T04:00:00.000000+00:00"
    _spend_at(s, "2026-10-01T03:59:59.000000+00:00", 100.0)   # last month, local time
    _spend_at(s, "2026-10-05T12:00:00.000000+00:00", 2.0)
    _spend_at(s, "2026-10-11T03:59:59.999999+00:00", 3.0)     # yesterday, local time
    _spend_at(s, "2026-10-11T04:00:00.000000+00:00", 0.5)
    _spend_at(s, "2026-10-11T20:00:00.000000+00:00", None)    # price unknown
    assert s.spend_totals(day, month) == {"today": 0.5, "month": 5.5, "unknown": 1}


def test_spend_summary_by_local_day_model_and_chat(tmp_path, monkeypatch):
    import time
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        s = Store(tmp_path)
        s.create_project("p")
        s.create_chat("c", "p", "Ghz talk", "sonnet")
        _spend_at(s, "2026-10-11T03:00:00.000000+00:00", 1.0)                       # Oct 10 local
        _spend_at(s, "2026-10-11T05:00:00.000000+00:00", 2.0, model="claude-opus-5-5")
        _spend_at(s, "2026-10-11T06:00:00.000000+00:00", None, chat="gone", model="local-coder")
        out = s.spend_summary("2026-10-01T04:00:00.000000+00:00")
        assert [(r["key"], r["calls"], r["usd"], r["unknown"]) for r in out["by_day"]] == [
            ("2026-10-11", 2, 2.0, 1), ("2026-10-10", 1, 1.0, 0)]
        assert [(r["key"], r["usd"]) for r in out["by_model"]] == [
            ("claude-opus-5-5", 2.0), ("claude-sonnet-5-5", 1.0), ("local-coder", None)]
        assert [(r["key"], r["title"], r["usd"], r["input_tokens"]) for r in out["by_chat"]] == [
            ("c", "Ghz talk", 3.0, 20), ("gone", "(deleted chat)", None, 10)]
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
