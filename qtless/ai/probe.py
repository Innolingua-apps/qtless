"""AI → Settings' Test: does a provider answer, and can its model drive qtless's tools?

Two steps: `reach` lists the provider's models (free; proves the URL and
the key; Amazon Bedrock lists none, so its turn proves them), then `tools` makes one small turn
that must call a `ping` tool (a model that answers in words cannot run qtless's tools). The
result is {ok, model, models, steps: [{step, ok, ms,
detail}], error}; error is "[code] message\\nNext: …" with code no_key, unreachable, auth,
no_model, no_tools, capped, or a provider's own code. A server's own error text, which may echo
the key, is passed on only with anything that looks like a key masked."""
from __future__ import annotations

import time

import anyio

from ..errors import format_error, parse_error
from .config import KEYLIKE
from .config import Provider as Entry
from .providers import ProviderError, Settings, make

TIMEOUT_S = 20.0  # listing the models
TURN_TIMEOUT_S = 120.0  # the turn: a local server loads the model first (qwen3-coder:30b cold: ~30 s)
MAX_MODELS = 500
PING = {"name": "ping", "description": "Answer the connection test.",
        "input_schema": {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}}
SYSTEM = "This is a connection test. Call the ping tool once with ok set to true. Do not write anything else."
ASK = [{"role": "user", "content": [{"type": "text", "text": "Call ping with ok=true."}]}]


def _names(e: BaseException) -> set[str]:
    return {c.__name__ for c in type(e).__mro__}


async def run_test(p: Entry, model: str | None = None, provider=None, fetch_only: bool = False,
                   before_call=None, on_usage=None) -> dict:
    """Test ai.toml's entry `p` on `model` (default its first). `provider` replaces the one built
    from `p` (tests); `before_call()` returns a cap's message to stop before the paid turn;
    `on_usage(model, usage)` gets the turn's tokens."""
    model = model or (p.models[0] if p.models else None)
    out = {"ok": False, "model": model, "models": [], "steps": [], "error": None}
    where = p.base_url or {"anthropic": "the Anthropic API", "bedrock": "Amazon Bedrock"}.get(p.kind, "the OpenAI API")

    def step(name, ok, t0, detail=""):
        out["steps"].append({"step": name, "ok": ok, "ms": round((time.monotonic() - t0) * 1000), "detail": detail})

    def fail(code, message, next_step):
        out["error"] = format_error(code, message, next_step)
        return out

    t0 = time.monotonic()
    if provider is None:
        try:
            provider = make(p)
        except ProviderError as e:
            step("reach", False, t0, "not started")
            out["error"] = str(e)
            return out
    try:
        client = getattr(provider, "client", None)
        if client is None:  # a scripted provider (QTLESS_AI_FAKE): nothing to list
            step("reach", True, t0, "scripted provider: no model list")
        elif p.kind == "bedrock":  # Bedrock has no models endpoint: the turn shows it answers
            if fetch_only:  # Fetch models: Claude's current ids on Bedrock, to pick from
                from .config import BEDROCK_MODELS
                out["models"] = list(BEDROCK_MODELS)
            step("reach", True, t0, "Amazon Bedrock does not list its models; the turn checks the connection")
        else:
            try:
                with anyio.fail_after(TIMEOUT_S):
                    async for m in await client.models.list():
                        out["models"].append(m.id)
                        if len(out["models"]) >= MAX_MODELS:
                            break
                step("reach", True, t0, f"{len(out['models'])} models")
            except TimeoutError:
                step("reach", False, t0)
                return fail("unreachable", f"{where} did not answer in {TIMEOUT_S:g} s",
                            "check that the server runs and the base URL")
            except Exception as e:  # noqa: BLE001 - every SDK error becomes a code; none is quoted
                names, status = _names(e), getattr(e, "status_code", None)
                if status in (401, 403):
                    step("reach", False, t0)
                    return fail("auth", f"{where} refused the key ({status})", "check the key, then save it again")
                if status == 404:  # the server does not list models (some OpenAI-compatible ones)
                    step("reach", True, t0, "the server does not list its models")
                elif "APIConnectionError" in names or "TransportError" in names or "ConnectError" in names:
                    step("reach", False, t0)
                    return fail("unreachable", f"cannot connect to {where}", "check that the server runs and the base URL")
                elif isinstance(e, TypeError) and "authentication" in str(e):  # the Anthropic SDK: no credential
                    step("reach", False, t0)
                    return fail("no_key", f"no key for {p.name}", "save a key for it")
                elif status is not None:
                    step("reach", False, t0)
                    return fail("unreachable", f"{where} answered {status}", "check the base URL; try again later")
                else:
                    step("reach", False, t0)
                    return fail("api_error", f"listing the models failed ({type(e).__name__})",
                                "check the provider's settings; try again later")
        if fetch_only:
            out["ok"] = True
            return out
        if model is None:
            return fail("no_model", f"{p.name} lists no model to test", "add a model to the provider")
        if out["models"] and model not in out["models"]:
            shown = ", ".join(out["models"][:8]) + (" …" if len(out["models"]) > 8 else "")
            return fail("no_model", f"{where} does not serve {model}; it serves {shown}",
                        "pick one of those models for the provider")
        capped = before_call() if before_call else None
        if capped:
            return fail("capped", parse_error(capped)[1], "raise the cap, or test tomorrow")
        t1, content, error, usage = time.monotonic(), [], None, None
        try:
            with anyio.fail_after(TURN_TIMEOUT_S):
                async for ev in provider.stream(SYSTEM, ASK, [PING], Settings(model=model, effort="low", max_tokens=2048)):
                    if ev["type"] == "usage":
                        usage = ev
                    elif ev["type"] == "message":
                        content = ev["content"]
                    elif ev["type"] == "error":
                        error = ev["message"]
        except TimeoutError:
            step("tools", False, t1)
            return fail("unreachable", f"{model} did not finish a short turn in {TURN_TIMEOUT_S:g} s",
                        "try again; a local model may still be loading")
        finally:
            if usage and on_usage:
                on_usage(model, usage)
        if error:
            step("tools", False, t1)
            code = error[1:].split("]")[0]
            if code == "no_key":
                return fail("auth", f"{where} refused the key", "check the key, then save it again")
            if code == "network":
                return fail("unreachable", f"cannot connect to {where}", "check that the server runs and the base URL")
            if error.startswith("[api_error] 404"):
                return fail("no_model", f"{where} does not serve {model}", "pick a model the server lists")
            if "does not support tools" in error:  # Ollama's 400 for a model without tool calling
                return fail("no_tools", f"{model} cannot call tools, so it cannot run qtless's tools",
                            "pick a model that supports tool calling (for Ollama, one with the tools tag)")
            out["error"] = KEYLIKE.sub("(not shown)", error)
            return out
        if any(b.get("type") == "tool_use" and b.get("name") == "ping" for b in content):
            step("tools", True, t1, f"{model} called a tool")
            out["ok"] = True
            return out
        step("tools", False, t1)
        return fail("no_tools", f"{model} answered without calling the tool, so it cannot run qtless's tools",
                    "pick a model that supports tool calling (for Ollama, one with the tools tag)")
    finally:
        close = getattr(provider, "aclose", None)
        if close is not None:
            await close()
