"""AI → Settings' Test: reach the provider (list its models), then one turn that must call a tool."""
import json
from pathlib import Path

import anyio
import pytest

anthropic = pytest.importorskip("anthropic")
openai = pytest.importorskip("openai")
import httpx2 as httpx  # noqa: E402 - the SDKs' HTTP client

from qtless.ai import probe  # noqa: E402
from qtless.ai.claude import AnthropicProvider  # noqa: E402
from qtless.ai.config import Provider  # noqa: E402
from qtless.ai.openai_compat import OpenAICompatProvider  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
LOCAL = Provider("local", "openai", ("qwen3-coder:30b",), base_url="http://local/v1", key_env="")
ANT = Provider("anthropic", "anthropic", ("claude-sonnet-5-5",))


def _models_json(kind, ids):
    if kind == "openai":
        return {"object": "list", "data": [{"id": i, "object": "model", "created": 0, "owned_by": "x"} for i in ids]}
    return {"data": [{"id": i, "type": "model", "display_name": i, "created_at": "2026-01-01T00:00:00Z"} for i in ids],
            "has_more": False, "first_id": ids[0] if ids else None, "last_id": ids[-1] if ids else None}


def _server(kind, models=("qwen3-coder:30b", "claude-sonnet-5-5"), chat="tool_call.sse", models_status=200,
            seen=None):
    """A stub server: GET .../models and the chat call; the fixture's tool is renamed to ping."""
    def handler(req):
        path = req.url.path
        if seen is not None:
            seen.append(path)
        if path.endswith("/models"):
            if models_status != 200:
                return httpx.Response(models_status, json={"error": {"message": "no", "type": "x"}})
            return httpx.Response(200, json=_models_json(kind, list(models)))
        sub = FIX / ("openai" if kind == "openai" else "anthropic")
        text = (sub / chat).read_text().replace('"name":"info"', '"name":"ping"').replace('"name":"run"', '"name":"ping"')
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=text)
    return handler


def _provider(kind, handler):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    if kind == "openai":
        return OpenAICompatProvider(client=openai.AsyncOpenAI(api_key="none", base_url="http://local/v1",
                                                              max_retries=0, http_client=http))
    return AnthropicProvider(anthropic.AsyncAnthropic(api_key="test-key", max_retries=0, http_client=http))


def _run(p, provider, **kw):
    return anyio.run(lambda: probe.run_test(p, provider=provider, **kw))


def _code(res):
    assert not res["ok"] and res["error"].count("\nNext: ") == 1, res
    return res["error"].split("]")[0].lstrip("[")


@pytest.mark.parametrize("kind,p", [("openai", LOCAL), ("anthropic", ANT)])
def test_a_provider_that_answers_and_calls_the_tool_passes(kind, p):
    spent = []
    res = _run(p, _provider(kind, _server(kind)), on_usage=lambda model, u: spent.append((model, u)))
    assert res["ok"] and res["error"] is None and [s["step"] for s in res["steps"]] == ["reach", "tools"]
    assert all(s["ok"] and s["ms"] >= 0 for s in res["steps"]) and "qwen3-coder:30b" in res["models"]
    assert res["model"] == p.models[0] and spent and spent[-1][0] == p.models[0]


def test_an_unreachable_server_is_unreachable():
    def down(req):
        raise httpx.ConnectError("refused")
    res = _run(LOCAL, _provider("openai", down))
    assert _code(res) == "unreachable" and len(res["steps"]) == 1


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_key_is_auth(status):
    assert _code(_run(ANT, _provider("anthropic", _server("anthropic", models_status=status)))) == "auth"


def test_a_model_the_server_does_not_list_is_no_model_and_no_turn_is_made():
    seen = []
    res = _run(LOCAL, _provider("openai", _server("openai", models=("llama3",), seen=seen)))
    assert _code(res) == "no_model" and "llama3" in res["error"] and all(p.endswith("/models") for p in seen)


def test_a_model_that_answers_without_the_tool_is_no_tools():
    res = _run(LOCAL, _provider("openai", _server("openai", chat="text.sse")))
    assert _code(res) == "no_tools" and res["steps"][0]["ok"] and not res["steps"][1]["ok"]


def test_a_reached_cap_skips_the_turn():
    seen = []
    res = _run(LOCAL, _provider("openai", _server("openai", seen=seen)),
               before_call=lambda: "[budget] the daily cap of $5.00 is reached\nNext: raise it")
    assert _code(res) == "capped" and "daily cap" in res["error"] and all(p.endswith("/models") for p in seen)


def test_no_key_is_no_key(monkeypatch):
    monkeypatch.delenv("LOCAL_KEY", raising=False)
    res = _run(Provider("local", "openai", ("m",), base_url="http://local/v1", key_env="LOCAL_KEY"), None)
    assert _code(res) == "no_key" and "LOCAL_KEY" in res["error"]


def test_a_server_that_does_not_answer_in_time_is_unreachable(monkeypatch):
    monkeypatch.setattr(probe, "TIMEOUT_S", 0.2)

    async def slow(req):
        await anyio.sleep(5)
    res = _run(LOCAL, _provider("openai", slow))
    assert _code(res) == "unreachable" and "0.2 s" in res["error"]


def test_a_server_without_a_model_list_still_gets_the_tool_turn():
    res = _run(LOCAL, _provider("openai", _server("openai", models_status=404)))
    assert res["ok"] and res["models"] == [] and "does not list" in res["steps"][0]["detail"]


def test_fetch_only_stops_after_listing_the_models():
    seen = []
    res = _run(LOCAL, _provider("openai", _server("openai", seen=seen)), fetch_only=True)
    assert res["ok"] and [s["step"] for s in res["steps"]] == ["reach"] and "qwen3-coder:30b" in res["models"]
    assert all(p.endswith("/models") for p in seen)


def test_the_named_model_is_the_one_tested():
    res = _run(LOCAL, _provider("openai", _server("openai")), model="claude-sonnet-5-5")
    assert res["ok"] and res["model"] == "claude-sonnet-5-5"


def test_a_scripted_provider_skips_the_model_list(monkeypatch):
    from qtless.ai.fake import scripted

    res = _run(ANT, scripted("probe"))
    assert res["ok"] and "scripted" in res["steps"][0]["detail"]
    assert _code(_run(ANT, scripted("echo"))) == "no_tools"


def test_no_error_quotes_the_key(monkeypatch):
    def refuse(req):
        return httpx.Response(401, json={"error": {"message": "bad key sk-SENTINEL-0123456789", "type": "x"}})
    res = _run(LOCAL, _provider("openai", refuse))
    assert _code(res) == "auth" and "SENTINEL" not in json.dumps(res)


def test_a_turn_that_does_not_finish_in_time_is_unreachable(monkeypatch):
    monkeypatch.setattr(probe, "TURN_TIMEOUT_S", 0.2)
    base = _server("openai")

    async def slow_chat(req):
        if req.url.path.endswith("/models"):
            return base(req)
        await anyio.sleep(5)
    res = _run(LOCAL, _provider("openai", slow_chat))
    assert _code(res) == "unreachable" and "short turn in 0.2 s" in res["error"] and res["steps"][0]["ok"]


def test_a_model_the_server_says_cannot_use_tools_is_no_tools():
    base = _server("openai")

    def refuse_tools(req):  # Ollama's answer for a model without tool support
        if req.url.path.endswith("/models"):
            return base(req)
        return httpx.Response(400, json={"error": {"message": "registry.ollama.ai/library/gemma3:4b does not support tools",
                                                   "type": "api_error"}})
    assert _code(_run(LOCAL, _provider("openai", refuse_tools))) == "no_tools"


def test_a_server_error_passed_on_has_key_like_text_masked():
    base = _server("openai")

    def boom(req):
        if req.url.path.endswith("/models"):
            return base(req)
        return httpx.Response(500, json={"error": {"message": "upstream rejected sk-SENTINELabcdef0123456789", "type": "x"}})
    res = _run(LOCAL, _provider("openai", boom))
    assert not res["ok"] and res["error"].startswith("[api_error] 500") and "SENTINEL" not in res["error"]


def test_an_unexpected_error_listing_models_is_a_result_not_a_crash():
    def odd(req):
        raise RuntimeError("something odd")
    res = _run(LOCAL, _provider("openai", odd))
    assert not res["ok"] and res["error"].startswith("[") and "\nNext: " in res["error"]
