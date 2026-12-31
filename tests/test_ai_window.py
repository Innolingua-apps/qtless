"""A long chat is sent shortened to fit the model's context window."""
import copy

import anyio

from qtless.ai.fake import FakeProvider, reply
from qtless.ai.loop import AgentLoop, Stop
from qtless.ai.providers import Settings
from qtless.ai.window import HIGH, LEFT_OUT, LOW, RECENT, Window
from qtless.tools import Registry


def user(text):
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def turn(k, size):
    """A person's message, a tool call, its big result and an answer."""
    tid = f"toolu_w{k}"
    return [user(f"question {k}"),
            {"role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": "echo", "input": {"text": "x"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "r" * size,
                                          "is_error": False}]},
            {"role": "assistant", "content": [{"type": "text", "text": f"answer {k}"}]}]


def chat(turns, size):
    return [m for k in range(turns) for m in turn(k, size)] + [user("and now?")]


def results(msgs):
    return [b["content"] for m in msgs if m["role"] == "user" for b in m["content"] if b["type"] == "tool_result"]


def test_a_short_chat_is_sent_as_it_is():
    w, msgs = Window(10_000), chat(2, 1000)
    assert w.fit("sys", [], msgs) is None and w.view(msgs) == msgs


def test_old_tool_results_are_stubbed_first_then_kept_stable():
    msgs = chat(8, 3000)  # about 8 * 1000 tokens at 3 characters a token
    kept = copy.deepcopy(msgs)
    w = Window(8000)
    assert w.size("sys", [], msgs) > HIGH * w.tokens
    note = w.fit("sys", [], msgs)
    assert note.startswith("This chat is long, so older tool results are now left out")
    sent = w.view(msgs)
    assert w.size("sys", [], msgs) <= LOW * w.tokens and msgs == kept  # the transcript is not changed
    assert results(sent)[0].startswith("[trimmed] this tool result (3000 characters) was left out")
    assert results(sent)[-1] == "r" * 3000 and sent[-RECENT:] == msgs[-RECENT:]  # the newest stay whole
    assert [m["role"] for m in sent] == [m["role"] for m in msgs] and w.drop == 0
    # the next call adds a little: nothing more is cut, and what was sent before is sent again
    msgs += [{"role": "assistant", "content": [{"type": "text", "text": "ok"}]}, user("more")]
    assert w.fit("sys", [], msgs) is None and w.view(msgs)[:len(sent)] == sent


def test_past_the_tool_results_old_turns_are_left_out():
    msgs = [m for k in range(10) for m in (user("q" * 3000), {"role": "assistant", "content": [
        {"type": "text", "text": f"answer {k}"}]})] + [user("now")]
    w = Window(6000)
    note = w.fit("sys", [], msgs)
    sent = w.view(msgs)
    assert "earlier turns and tool results are now left out" in note and w.drop > 0
    assert sent[0]["role"] == "user" and sent[0]["content"][0]["text"] == LEFT_OUT  # a turn's start, marked
    assert sent[0]["content"][1]["text"] == "q" * 3000 and sent[-1] == msgs[-1]
    assert w.size("sys", [], msgs) <= LOW * w.tokens


def test_a_retry_that_takes_messages_away_works_the_cut_out_again():
    msgs = chat(8, 3000)
    w = Window(8000)
    w.fit("sys", [], msgs)
    w.trim, w.drop = 30, 30  # as if the transcript had been longer
    w.fit("sys", [], msgs)
    assert w.trim <= len(msgs) - RECENT and w.view(msgs)[-1] == msgs[-1]


def test_the_ratio_is_learned_from_usage():
    w = Window(8000)
    w.measured(40_000, {"input_tokens": 2000, "cache_read_tokens": 8000})
    assert w.ratio == 4.0
    w.measured(100, {"input_tokens": 20})  # too small to say
    assert w.ratio == 4.0


def _loop(provider, window):
    reg = Registry()

    @reg.tool("Echo the text back.")
    def echo(text: str) -> dict:
        return {"echo": text}

    return AgentLoop(provider, reg, Settings(), "sys", window=window)


def test_the_loop_sends_the_shortened_chat_with_a_notice():
    msgs = chat(8, 3000)
    p = FakeProvider([reply("fine")])
    events, appended = [], []
    anyio.run(_loop(p, Window(8000)).run, copy.deepcopy(msgs), events.append, appended.append, Stop())
    notices = [e for e in events if e["type"] == "notice"]
    assert len(notices) == 1 and "left out" in notices[0]["message"]
    assert results(p.requests[0]["messages"])[0].startswith("[trimmed]")
    assert appended == [{"role": "assistant", "content": [{"type": "text", "text": "fine"}]}]


def test_a_too_long_error_shortens_and_calls_again_once():
    msgs = chat(4, 3000)
    too_long = [{"type": "error", "message": "[too_long] the chat no longer fits the model's context window\nNext: x"}]
    p = FakeProvider([too_long, reply("fine")])
    events = []
    w = Window(200_000)  # the configured window is wrong: the API says no
    out = anyio.run(_loop(p, w).run, copy.deepcopy(msgs), events.append, lambda m: None, Stop())
    assert [e["type"] for e in events if e["type"] in ("notice", "error", "text")] == ["notice", "text"]
    assert len(p.requests) == 2 and out["calls"] == 1 and w.tokens < 200_000
    assert results(p.requests[0]["messages"])[0] == "r" * 3000
    assert results(p.requests[1]["messages"])[0].startswith("[trimmed]")
    # refused again: the error goes to the person
    p2, events2 = FakeProvider([too_long, too_long]), []
    anyio.run(_loop(p2, Window(200_000)).run, copy.deepcopy(msgs), events2.append, lambda m: None, Stop())
    assert [e["type"] for e in events2 if e["type"] in ("notice", "error")] == ["notice", "error"]
    assert len(p2.requests) == 2


def test_a_chat_keeps_its_whole_transcript_and_its_cut(tmp_path, monkeypatch):
    from qtless.chat import Chats
    from qtless.store import Store

    conf = tmp_path / "ai.toml"
    conf.write_text('[[provider]]\nname = "anthropic"\nkind = "anthropic"\nmodels = ["claude-sonnet-5-5"]\n'
                    'context = 3000\n')
    monkeypatch.setenv("QTLESS_AI_CONFIG", str(conf))
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    p = FakeProvider([reply(f"answer {k}") for k in range(4)])
    c = Chats(tmp_path, provider=p).new("p")
    seen = []
    for k in range(4):
        seen.append([e for e in c.send(f"{k} " + "q" * 3000) if e["type"] == "notice"])
    assert not seen[0] and any(seen)  # shortened once the chat outgrew the window
    assert p.requests[-1]["messages"][0]["content"][0]["text"] == LEFT_OUT
    s = Store(tmp_path)
    try:
        stored = s.chat_messages(c.id)
    finally:
        s.close()
    assert len(stored) == 8 and stored[0]["content"][0]["text"].startswith("0 q")  # nothing was taken out
    assert c.window.tokens == 3000 and c.window.drop > 0
    old = c.window
    c.window.model = "another-model"  # as after a switch: the next turn works the cut out anew
    list(c.send("after a switch"))
    assert c.window is not old and c.window.model == "claude-sonnet-5-5"
