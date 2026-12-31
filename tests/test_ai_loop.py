"""The neutral provider side, the scripted provider and the agent loop."""
import anyio
import pytest

from qtless.ai import fake, providers
from qtless.ai.fake import FakeProvider, reply


def _drain(provider, messages, system="sys"):
    async def go():
        return [ev async for ev in provider.stream(system, messages, [], providers.Settings())]
    return anyio.run(go)


def user(text):
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def test_model_names():
    with pytest.raises(providers.ProviderError, match=r"^\[unknown_model\]"):
        providers.for_model("gpt-x")


def test_a_reply_is_deltas_then_message_usage_stop():
    evs = reply("Hello there", [("info", {})])
    assert [e["type"] for e in evs] == ["text_delta", "text_delta", "message", "usage", "stop"]
    assert "".join(e["text"] for e in evs[:2]) == "Hello there"
    content = evs[2]["content"]
    assert content[0] == {"type": "text", "text": "Hello there"} and content[1]["name"] == "info"
    assert evs[-1] == {"type": "stop", "reason": "tool_use", "category": None}


def test_the_fake_plays_its_script_records_requests_then_uses_its_brain():
    p = FakeProvider([reply("one")], brain=lambda system, messages: reply("brain: " + system))
    assert _drain(p, [user("a")])[2]["content"] == [{"type": "text", "text": "one"}]
    assert _drain(p, [user("b")], "S")[2]["content"] == [{"type": "text", "text": "brain: S"}]
    assert [r["messages"][-1]["content"][0]["text"] for r in p.requests] == ["a", "b"]


@pytest.mark.parametrize("mode, said, expect", [
    ("echo", ["hi"], "hi"),
    ("memory", ["[editor]\n\none", "two"], "seen: one | two"),
])
def test_scripted_modes(mode, said, expect):
    msgs = []
    for k, text in enumerate(said):
        msgs += [user(text)] + ([{"role": "assistant", "content": [{"type": "text", "text": "x"}]}]
                                if k < len(said) - 1 else [])
    assert _drain(fake.scripted(mode), msgs)[-3]["content"][0]["text"] == expect


import threading  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

from qtless.ai.loop import AgentLoop, Stop, result_text  # noqa: E402
from qtless.ai.providers import Settings  # noqa: E402
from qtless.tools import Registry  # noqa: E402


def _toys():
    reg = Registry()

    @reg.tool("Echo the text back.")
    def echo(text: str) -> dict:
        return {"echo": text}

    @reg.tool("Wait a while.")
    async def slow(seconds: float) -> dict:
        await anyio.sleep(seconds)
        return {"slept": seconds}

    @reg.tool("Return odd data.")
    def odd() -> dict:
        return {"x": np.float64(0.5), "where": Path("/tmp")}

    return reg


def _run(provider, history=None, stop=None, **kw):
    events, appended = [], []
    loop = AgentLoop(provider, _toys(), Settings(), "sys", **kw)
    out = anyio.run(loop.run, history or [user("hi")], events.append, appended.append, stop or Stop())
    return out, events, appended


def _kinds(events):
    return [e["type"] for e in events if e["type"] not in ("usage", "text_delta")]


def test_a_tool_call_and_its_result_then_the_answer():
    p = FakeProvider([reply("Echoing.", [("echo", {"text": "a"})]), reply("Done.")])
    out, events, appended = _run(p)
    assert _kinds(events) == ["text", "tool_call", "tool_result", "text"]
    call, res = events[[e["type"] for e in events].index("tool_call")], next(e for e in events if e["type"] == "tool_result")
    assert call["name"] == "echo" and call["input"] == {"text": "a"} and res["id"] == call["id"]
    assert res == {**res, "text": '{"echo": "a"}', "error": False} and res["at"] >= call["at"]
    assert [m["role"] for m in appended] == ["assistant", "user", "assistant"]
    assert appended[1]["content"] == [{"type": "tool_result", "tool_use_id": call["id"], "content": '{"echo": "a"}',
                                       "is_error": False}]
    assert p.requests[1]["messages"][-1] == appended[1] and p.requests[0]["tools"] == ["echo", "slow", "odd"]
    assert out == {"calls": 2, "stopped": False, "usage": {"input_tokens": 200, "output_tokens": 40,
                                                           "cache_read_tokens": 0, "cache_write_tokens": 0}}


def test_parallel_calls_run_in_order_and_answer_together():
    p = FakeProvider([reply("", [("echo", {"text": "a"}), ("echo", {"text": "b"})]), reply("ok")])
    _, events, appended = _run(p)
    assert _kinds(events) == ["tool_call", "tool_call", "tool_result", "tool_result", "text"]
    assert [b["content"] for b in appended[1]["content"]] == ['{"echo": "a"}', '{"echo": "b"}']


def test_a_tool_error_goes_back_to_the_model():
    _, events, appended = _run(FakeProvider([reply("", [("nosuch", {})]), reply("sorry")]))
    res = next(e for e in events if e["type"] == "tool_result")
    assert res["error"] and res["text"].startswith("[unknown_tool]") and appended[1]["content"][0]["is_error"]


def test_odd_tool_data_becomes_text():
    _, events, _ = _run(FakeProvider([reply("", [("odd", {})]), reply("ok")]))
    assert next(e for e in events if e["type"] == "tool_result")["text"] == '{"x": 0.5, "where": "/tmp"}'
    assert result_text("plain") == "plain"


@pytest.mark.parametrize("stop, category, message", [
    ("refusal", "cyber", "[refused] the model declined this request (cyber); its reply stays in this chat, so use "
                         "Retry on your message to send it again or rephrase it"),
    ("max_tokens", None, "[cut off] the reply reached its length limit (max_tokens); ask for a shorter answer or "
                         "split the task"),
])
def test_refusal_and_cut_off_end_the_turn_and_answer_open_calls(stop, category, message):
    _, events, appended = _run(FakeProvider([reply("", [("echo", {"text": "a"})], stop=stop, category=category)]))
    assert [e["message"] for e in events if e["type"] == "error"] == [message]
    assert "tool_call" not in _kinds(events)
    assert appended[-1]["role"] == "user" and appended[-1]["content"][0]["is_error"]  # the transcript stays valid


def test_a_provider_error_ends_the_turn():
    _, events, appended = _run(FakeProvider([[{"type": "error", "message": "[network] down"}]]))
    assert _kinds(events) == ["error"] and appended == []


def test_stop_while_a_model_call_streams_appends_nothing():
    stop = Stop()
    threading.Timer(0.2, stop.turn.set).start()
    out, events, appended = _run(FakeProvider([[{"type": "hang"}]]), stop=stop)
    assert out["stopped"] and appended == [] and "error" not in _kinds(events)


def test_stop_during_parallel_calls_answers_every_call():
    stop = Stop()
    p = FakeProvider([reply("", [("echo", {"text": "a"}), ("slow", {"seconds": 30}), ("echo", {"text": "c"})])])
    threading.Timer(0.5, stop.turn.set).start()
    out, events, appended = _run(p, stop=stop)
    assert out["stopped"]
    results = appended[-1]["content"]
    assert [r["is_error"] for r in results] == [False, True, True]
    assert all(r["content"].startswith("[stopped]") for r in results[1:])
    assert [e["error"] for e in events if e["type"] == "tool_result"] == [False, True, True]


def test_a_check_before_a_call_and_the_call_limit_stop_the_turn():
    _, events, _ = _run(FakeProvider([reply("x")]), before_call=lambda: "[budget] daily cap of $5.00 reached")
    assert [e["message"] for e in events if e["type"] == "error"] == ["[budget] daily cap of $5.00 reached"]
    p = FakeProvider(brain=lambda s, m: reply("", [("echo", {"text": "again"})]))
    out, events, _ = _run(p, max_calls=3)
    assert out["calls"] == 3 and events[-1]["message"].startswith("[limit] this turn made 3 model calls")


def test_a_tool_call_left_unanswered_by_a_restart_is_answered_before_the_next_call():
    use = {"type": "tool_use", "id": "toolu_x", "name": "echo", "input": {"text": "a"}}
    history = [user("go"), {"role": "assistant", "content": [use]}, user("still there?")]
    p = FakeProvider([reply("yes")])
    _, _, appended = _run(p, history=history)
    sent = p.requests[0]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user", "user"]
    assert sent[2]["content"][0]["tool_use_id"] == "toolu_x" and sent[2]["content"][0]["is_error"]
    assert sent[2]["content"][0]["content"].startswith("[stopped]")
    assert [m["role"] for m in appended] == ["assistant"]  # the repair is not stored: the store stays append-only


def _use(i, o=0, r=0, w=0):
    return {"type": "usage", "input_tokens": i, "output_tokens": o, "cache_read_tokens": r, "cache_write_tokens": w}


def test_a_call_stopped_mid_stream_still_reports_its_usage_once():
    stop = Stop()
    threading.Timer(0.2, stop.turn.set).start()
    out, events, _ = _run(FakeProvider([[_use(1200, 1, 0, 900), {"type": "hang"}]]), stop=stop)
    usage = [e for e in events if e["type"] == "usage"]
    assert out["stopped"] and usage == [_use(1200, 1, 0, 900)]
    assert out["usage"]["input_tokens"] == 1200


def test_a_failed_call_reports_the_usage_it_saw_before_the_error():
    _, events, _ = _run(FakeProvider([[_use(500, 1), {"type": "error", "message": "[network] down"}]]))
    assert [e["type"] for e in events] == ["usage", "error"] and events[0]["input_tokens"] == 500


def test_usage_events_of_one_call_are_running_totals_and_the_last_one_counts():
    script = [[_use(100, 1), {"type": "text_delta", "text": "hi"}, _use(100, 40),
               {"type": "message", "content": [{"type": "text", "text": "hi"}]},
               {"type": "stop", "reason": "end_turn", "category": None}]]
    out, events, _ = _run(FakeProvider(script))
    assert [e for e in events if e["type"] == "usage"] == [_use(100, 40)]
    assert out["usage"]["output_tokens"] == 40


def test_every_call_of_a_turn_reports_its_usage():
    out, events, _ = _run(FakeProvider([reply("", [("info", {})], usage=(10, 2)), reply("done", usage=(20, 3))]))
    assert [e["input_tokens"] for e in events if e["type"] == "usage"] == [10, 20]
    assert out["usage"]["input_tokens"] == 30


# ---- agent loop edge cases

class _StopAtTheEnd(FakeProvider):
    """Plays one reply and sets Stop just after its last event, before the loop looks again."""

    def __init__(self, events, stop):
        super().__init__([events])
        self.stop = stop

    async def stream(self, system, messages, tools, settings):
        async for ev in super().stream(system, messages, tools, settings):
            yield ev
        self.stop.turn.set()


def test_a_stop_just_after_a_natural_end_is_not_a_stop():
    stop = Stop()
    out, events, appended = _run(_StopAtTheEnd(reply("done"), stop), stop=stop)
    assert not out["stopped"] and [m["role"] for m in appended] == ["assistant"]


def test_a_stream_that_ends_without_a_stop_reason_runs_no_tools():
    events = reply("", [("echo", {"text": "a"})])
    events[-1] = {"type": "stop", "reason": None, "category": None}  # no message_stop came
    _, ev, appended = _run(FakeProvider([events]))
    assert "tool_call" not in _kinds(ev)
    assert [e["message"] for e in ev if e["type"] == "error"][0].startswith("[provider] the model call ended early")
    assert appended[-1]["role"] == "user" and appended[-1]["content"][0]["is_error"]  # the transcript stays valid


def test_an_empty_reply_is_not_stored():
    _, events, appended = _run(FakeProvider([reply("")]))
    assert appended == [] and "error" not in _kinds(events)


def test_the_refusal_points_to_retry():
    _, events, _ = _run(FakeProvider([reply("", stop="refusal", category="cyber")]))
    (msg,) = [e["message"] for e in events if e["type"] == "error"]
    assert msg.startswith("[refused] the model declined this request (cyber)") and "Retry" in msg


BAD = [{"type": "error", "message": "[bad_output] the model's tool input was not valid JSON "
                                    "(expected value at line 1 column 9)\nNext: send again"}]


def test_a_tool_input_that_does_not_parse_is_sent_again_once():
    p = FakeProvider([BAD, reply("Done.")])
    out, events, appended = _run(p)
    assert _kinds(events) == ["notice", "text"] and len(p.requests) == 2 and out["calls"] == 2
    assert "column 9" in events[0]["message"] and appended == [{"role": "assistant", "content": [
        {"type": "text", "text": "Done."}]}]
    # twice in a row: the error goes out with the parser's text
    p2 = FakeProvider([BAD, BAD])
    _, events2, _ = _run(p2)
    assert _kinds(events2) == ["notice", "error"] and len(p2.requests) == 2
    assert "column 9" in events2[-1]["message"]


def test_the_retry_is_once_per_call_not_once_per_turn():
    p = FakeProvider([BAD, reply("", [("echo", {"text": "a"})]), BAD, reply("Done.")])
    _, events, _ = _run(p)
    assert _kinds(events) == ["notice", "tool_call", "tool_result", "notice", "text"] and len(p.requests) == 4
