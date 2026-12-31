"""The Anthropic adapter against recorded stream fixtures (no network)."""
import json
from pathlib import Path

import anyio
import pytest

anthropic = pytest.importorskip("anthropic")
import httpx2 as httpx  # noqa: E402 - the SDK's HTTP client

from qtless.ai.claude import AnthropicProvider, merged, request  # noqa: E402
from qtless.ai.providers import Settings  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "anthropic"
TOOLS = [{"name": "info", "description": "d", "input_schema": {"type": "object", "properties": {}}},
         {"name": "run", "description": "r", "input_schema": {"type": "object", "properties": {}}}]


def user(text):
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def _provider(handler):
    client = anthropic.AsyncAnthropic(api_key="test-key", max_retries=0,
                                      http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return AnthropicProvider(client)


def _sse(name, seen=None):
    def handler(req):
        if seen is not None:
            seen.append(json.loads(req.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=(FIX / name).read_text())
    return handler


def _drain(provider, messages=None):
    async def go():
        return [e async for e in provider.stream("SYS", messages or [user("hi")], TOOLS, Settings())]
    return anyio.run(go)


def test_the_request_caches_the_prefix_and_asks_for_summarized_adaptive_thinking():
    r = request("SYS", [user("hi")], TOOLS, Settings(effort="low"))
    assert r["model"] == "claude-sonnet-5-5" and r["max_tokens"] == 64000
    assert r["system"] == [{"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}]
    assert r["thinking"] == {"type": "adaptive", "display": "summarized"} and r["output_config"] == {"effort": "low"}
    assert r["cache_control"] == {"type": "ephemeral"}  # the conversation as well
    assert [t.get("cache_control") for t in r["tools"]] == [None, {"type": "ephemeral"}]
    assert all(t["eager_input_streaming"] for t in r["tools"]) and "fallbacks" not in r
    assert TOOLS[1].get("cache_control") is None  # the caller's tools are not changed


def test_consecutive_messages_of_one_role_are_merged():
    a = {"role": "assistant", "content": [{"type": "text", "text": "x"}]}
    assert merged([user("a"), user("b"), a]) == [
        {"role": "user", "content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}, a]


def test_a_streamed_call_becomes_neutral_events_and_round_trips_exactly():
    seen = []
    events = _drain(_provider(_sse("tool_call.sse", seen)), [user("a"), user("b")])
    # usage is reported as it streams (a running total; the last one counts), then with the message
    assert [e["type"] for e in events] == ["usage", "thinking", "text_delta", "text_delta", "usage",
                                           "message", "usage", "stop"]
    assert events[0] == {"type": "usage", "input_tokens": 1200, "output_tokens": 1, "cache_read_tokens": 0,
                         "cache_write_tokens": 900}
    events = events[1:4] + events[5:]
    assert events[0]["text"] == "The person wants a GHZ state."
    assert events[3]["content"] == [
        {"type": "thinking", "thinking": "The person wants a GHZ state.", "signature": "c2lnbmF0dXJl"},
        {"type": "text", "text": "Building a GHZ state."},
        {"type": "tool_use", "id": "toolu_01", "name": "run",
         "input": {"circuit": {"family": "ghz", "n": 3}, "observable": "Z0", "seed": None}}]
    assert events[4] == {"type": "usage", "input_tokens": 1200, "output_tokens": 85, "cache_read_tokens": 0,
                         "cache_write_tokens": 900}
    assert events[5] == {"type": "stop", "reason": "tool_use", "category": None}
    (body,) = seen
    assert body["stream"] is True and len(body["messages"]) == 1  # the two user messages went as one
    assert body["thinking"]["display"] == "summarized" and body["tools"][-1]["cache_control"]


def test_a_refusal_carries_its_category():
    events = _drain(_provider(_sse("refusal.sse")))
    assert events[-1] == {"type": "stop", "reason": "refusal", "category": "cyber"}


@pytest.mark.parametrize("status, code", [(401, "[no_key]"), (429, "[rate_limited]"), (500, "[api_error] 500")])
def test_api_failures_become_an_error_event(status, code):
    events = _drain(_provider(lambda req: httpx.Response(status, json={"type": "error", "error": {
        "type": "x", "message": "nope"}})))
    assert [e["type"] for e in events] == ["error"] and events[0]["message"].startswith(code)


def test_a_prompt_too_long_is_its_own_error():  # the loop shortens the chat and calls again
    events = _drain(_provider(lambda req: httpx.Response(400, json={"type": "error", "error": {
        "type": "invalid_request_error", "message": "prompt is too long: 210000 tokens > 200000 maximum"}})))
    assert events[0]["message"].startswith("[too_long] the chat no longer fits") and "210000" in events[0]["message"]


def test_a_lost_connection_becomes_an_error_event():
    def handler(req):
        raise httpx.ConnectError("down")
    events = _drain(_provider(handler))
    assert events == [{"type": "error", "message": events[0]["message"]}]
    assert events[0]["message"].startswith("[network]")


def test_no_key_becomes_no_key(tmp_path, monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    client = anthropic.AsyncAnthropic(max_retries=0, http_client=httpx.AsyncClient(
        transport=httpx.MockTransport(_sse("tool_call.sse"))))
    events = _drain(AnthropicProvider(client))
    assert [e["type"] for e in events] == ["error"] and events[0]["message"].startswith("[no_key]")


def test_a_connection_lost_mid_stream_becomes_a_network_error():
    head = (FIX / "tool_call.sse").read_text()[:600].encode()

    class Broken(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield head
            raise httpx.ReadError("connection reset")

    events = _drain(_provider(lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"},
                                                         stream=Broken())))
    assert events[-1]["type"] == "error" and events[-1]["message"].startswith("[network]")
    # the input was sent and billed: its tokens arrived with message_start, before the drop
    assert events[0]["type"] == "usage" and events[0]["input_tokens"] == 1200


def test_aclose_closes_the_client():
    import anthropic as sdk
    import anyio

    from qtless.ai.claude import AnthropicProvider

    p = AnthropicProvider(client=sdk.AsyncAnthropic(api_key="sk-test"))
    anyio.run(p.aclose)
    assert p.client.is_closed()


def test_a_tool_input_that_does_not_parse_keeps_the_parser_text():
    events = _drain(_provider(_sse("bad_tool_input.sse")))
    err = events[-1]["message"]
    assert err.startswith("[bad_output] the model's tool input was not valid JSON (")
    assert err.split("\n")[0] != "[bad_output] the model's tool input was not valid JSON ()"
