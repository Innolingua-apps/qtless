"""The OpenAI-compatible adapter against stream fixtures (no network). text.sse and
tool_call.sse were recorded from Ollama (qwen3-coder:30b); split_args.sse is written by hand in
OpenAI's style: reasoning, arguments in pieces, two calls, a call ended with "stop"."""
import json
from pathlib import Path

import anyio
import pytest

openai = pytest.importorskip("openai")
import httpx2 as httpx  # noqa: E402 - the SDK's HTTP client

from qtless.ai.openai_compat import OpenAICompatProvider, messages_out, request  # noqa: E402
from qtless.ai.providers import Settings  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "openai"
TOOLS = [{"name": "info", "description": "d", "input_schema": {"type": "object", "properties": {}}}]
LOCAL = Settings(model="qwen3-coder:30b")


def user(text):
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def _provider(handler):
    client = openai.AsyncOpenAI(api_key="none", base_url="http://local/v1", max_retries=0,
                                http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return OpenAICompatProvider(client=client)


def _sse(name, seen=None):
    def handler(req):
        if seen is not None:
            seen.append(json.loads(req.content))
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=(FIX / name).read_text())
    return handler


def _drain(provider, messages=None):
    async def go():
        return [e async for e in provider.stream("SYS", messages or [user("hi")], TOOLS, LOCAL)]
    return anyio.run(go)


def test_the_request_streams_with_usage_and_function_tools():
    r = request("SYS", [user("hi")], TOOLS, LOCAL)
    assert r["model"] == "qwen3-coder:30b" and r["stream"] and r["stream_options"] == {"include_usage": True}
    assert r["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "hi"}]
    assert r["tools"] == [{"type": "function", "function": {"name": "info", "description": "d",
                                                            "parameters": TOOLS[0]["input_schema"]}}]
    assert "max_tokens" not in r and "tools" not in request("SYS", [user("hi")], [], LOCAL)


def test_neutral_messages_convert_tool_calls_results_and_drop_thinking():
    history = [user("run it"),
               {"role": "assistant", "content": [{"type": "thinking", "thinking": "t", "signature": "s"},
                                                 {"type": "text", "text": "Sure."},
                                                 {"type": "tool_use", "id": "toolu_1", "name": "run", "input": {"qasm": "x"}}]},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "{\"v\": 1}"},
                                            {"type": "text", "text": "and now?"}]},
               {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_2", "name": "info", "input": {}}]},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_2",
                                             "content": [{"type": "text", "text": "bad"}], "is_error": True}]}]
    assert messages_out("SYS", history)[1:] == [
        {"role": "user", "content": "run it"},
        {"role": "assistant", "content": "Sure.", "tool_calls": [
            {"id": "toolu_1", "type": "function", "function": {"name": "run", "arguments": "{\"qasm\": \"x\"}"}}]},
        {"role": "tool", "tool_call_id": "toolu_1", "content": "{\"v\": 1}"},
        {"role": "user", "content": "and now?"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "toolu_2", "type": "function", "function": {"name": "info", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "toolu_2", "content": "Error: bad"}]


def test_a_streamed_text_answer_becomes_neutral_events():
    seen = []
    events = _drain(_provider(_sse("text.sse", seen)))
    deltas = "".join(e["text"] for e in events if e["type"] == "text_delta")
    msg = next(e for e in events if e["type"] == "message")
    assert msg["content"] == [{"type": "text", "text": deltas}] and deltas
    assert [e for e in events if e["type"] == "usage"] == [
        {"type": "usage", "input_tokens": 16, "output_tokens": 5, "cache_read_tokens": 4, "cache_write_tokens": 0}]
    assert events[-1] == {"type": "stop", "reason": "end_turn", "category": None}
    assert seen[0]["model"] == "qwen3-coder:30b"


def test_a_recorded_tool_call_becomes_a_tool_use_block():
    events = _drain(_provider(_sse("tool_call.sse")))
    msg = next(e for e in events if e["type"] == "message")
    assert msg["content"] == [{"type": "tool_use", "id": "call_b09p4slh", "name": "info", "input": {}}]
    assert events[-1]["reason"] == "tool_use"


def test_arguments_in_pieces_reasoning_and_a_bad_id():
    events = _drain(_provider(_sse("split_args.sse")))
    assert {"type": "thinking", "text": "Two runs."} in events
    content = next(e for e in events if e["type"] == "message")["content"]
    assert content[0] == {"type": "text", "text": "Running both."}
    assert content[1] == {"type": "tool_use", "id": "call_1", "name": "run", "input": {"qasm": "x"}}
    assert content[2]["name"] == "info" and content[2]["input"] == {}
    assert content[2]["id"].startswith("call_") and " " not in content[2]["id"]  # Claude would refuse "bad id!"
    assert events[-1]["reason"] == "tool_use"  # calls made, though the server said "stop"
    usage = next(e for e in events if e["type"] == "usage")
    assert (usage["input_tokens"], usage["cache_read_tokens"], usage["output_tokens"]) == (40, 60, 20)


def test_tool_input_that_is_not_json_is_an_error():
    text = (FIX / "tool_call.sse").read_text().replace('"arguments":"{}"', '"arguments":"{oops"')
    events = _drain(_provider(lambda req: httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)))
    assert events[-1]["type"] == "error" and events[-1]["message"].startswith("[bad_output]")
    assert not any(e["type"] == "message" for e in events)


@pytest.mark.parametrize("status, code", [(401, "[no_key]"), (429, "[rate_limited]"), (404, "[api_error] 404"),
                                          (500, "[api_error] 500")])
def test_http_failures_become_one_error_event(status, code):
    events = _drain(_provider(lambda req: httpx.Response(status, json={"error": {"message": "nope"}})))
    assert len(events) == 1 and events[0]["type"] == "error"
    assert events[0]["message"].startswith(code) and "\nNext: " in events[0]["message"]


def test_a_context_overflow_is_its_own_error():
    events = _drain(_provider(lambda req: httpx.Response(400, json={"error": {
        "message": "This model's maximum context length is 32768 tokens"}})))
    assert len(events) == 1 and events[0]["message"].startswith("[too_long]")


def test_an_unreachable_server_is_a_network_error():
    def down(req):
        raise httpx.ConnectError("refused")
    events = _drain(_provider(down))
    assert events == [{"type": "error", "message": events[0]["message"]}]
    assert events[0]["message"].startswith("[network]")


def test_for_model_reads_the_key_from_key_env(tmp_path, monkeypatch):
    from qtless.ai import providers
    from qtless.ai.config import load_config

    f = tmp_path / "ai.toml"
    f.write_text('[[provider]]\nname = "or"\nkind = "openai"\nbase_url = "http://x/v1"\nkey_env = "OR_KEY"\n'
                 'models = ["vendor/model:free"]\n[[provider]]\nname = "local"\nkind = "openai"\n'
                 'base_url = "http://127.0.0.1:11434/v1"\nkey_env = ""\nmodels = ["qwen3-coder:30b"]\n')
    cfg = load_config(f)
    monkeypatch.delenv("OR_KEY", raising=False)
    with pytest.raises(providers.ProviderError, match=r"^\[no_key\] or needs a key in OR_KEY"):
        providers.for_model("or:vendor/model:free", cfg)
    monkeypatch.setenv("OR_KEY", "sk-or-test")
    assert providers.for_model("or:vendor/model:free", cfg).client.api_key == "sk-or-test"
    # a model id with ":" resolves with and without the provider in front
    assert cfg.model_for("local:qwen3-coder:30b")[1] == cfg.model_for("qwen3-coder:30b")[1] == "qwen3-coder:30b"
    assert providers.for_model("local:qwen3-coder:30b", cfg).client.api_key == "none"


def test_aclose_closes_the_client():
    import anyio

    from qtless.ai.openai_compat import OpenAICompatProvider

    p = OpenAICompatProvider(base_url="http://127.0.0.1:9/v1")
    anyio.run(p.aclose)
    assert p.client.is_closed()


def test_openai_adapter_takes_its_variable_from_keys_key_var(monkeypatch):
    from qtless.ai import keys, providers
    from qtless.ai.config import Provider

    p = Provider(name="x", kind="openai", base_url="http://x/v1", key_env="X_KEY", models=["m"])
    monkeypatch.setattr(keys, "key_var", lambda q: "OTHER_KEY")
    monkeypatch.delenv("OTHER_KEY", raising=False)
    monkeypatch.setenv("X_KEY", "wrong")
    with pytest.raises(providers.ProviderError, match=r"^\[no_key\] x needs a key in OTHER_KEY"):
        providers._openai(p)
    monkeypatch.setenv("OTHER_KEY", "right")
    assert providers._openai(p).client.api_key == "right"
