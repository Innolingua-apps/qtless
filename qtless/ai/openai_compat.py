"""OpenAI-compatible models through the official openai SDK.

One streamed `chat.completions` call per model turn, for OpenAI, OpenRouter and local servers
(Ollama, llama.cpp, vLLM) at a provider's `base_url`. The neutral messages (providers.py) are
converted on the way out: tool results become `tool` messages, tool calls the assistant's
`tool_calls`, and blocks only Claude reads (thinking) are left out, so a chat can switch to
this provider mid-way. The streamed answer comes back as neutral blocks: text, then tool_use
with the arguments parsed. Failures become an `error` event "[code] message\\nNext: ..."; the
SDK's own retries are the only ones."""
from __future__ import annotations

import json
import re
import uuid

import httpx2
import openai

from .providers import ProviderError, Settings

STOPS = {"stop": "end_turn", "tool_calls": "tool_use", "function_call": "tool_use",
         "length": "max_tokens", "content_filter": "refusal"}
TOOL_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")  # what Claude accepts, should the chat switch back

TOO_LONG = ("context length", "context_length", "context window", "too long", "too many tokens")


def tools_out(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                              "parameters": t.get("input_schema") or {"type": "object"}}}
            for t in tools]


def messages_out(system: str, messages: list[dict]) -> list[dict]:
    """The chat.completions messages for the neutral ones."""
    out: list[dict] = [{"role": "system", "content": system}]
    for m in messages:
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        if m["role"] == "assistant":
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                     for b in blocks if b.get("type") == "tool_use"]
            if text or calls:
                out.append({"role": "assistant", "content": text or None, **({"tool_calls": calls} if calls else {})})
            continue
        for b in blocks:  # tool results answer the calls just before them, so they go first
            if b.get("type") == "tool_result":
                content = b.get("content")
                if not isinstance(content, str):
                    content = "".join(c.get("text", "") for c in content or [] if isinstance(c, dict))
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                            "content": f"Error: {content}" if b.get("is_error") else content})
        if text:
            out.append({"role": "user", "content": text})
    return out


def request(system: str, messages: list[dict], tools: list[dict], settings: Settings) -> dict:
    """The chat.completions.create arguments for one call. No max_tokens: local servers cap it
    at their context, and OpenAI's own default is the model's limit."""
    r = {"model": settings.model, "messages": messages_out(system, messages), "stream": True,
         "stream_options": {"include_usage": True}}
    if tools:
        r["tools"] = tools_out(tools)
    return r


def usage(u) -> dict:
    cached = getattr(u.prompt_tokens_details, "cached_tokens", None) or 0
    return {"type": "usage", "input_tokens": max((u.prompt_tokens or 0) - cached, 0),
            "output_tokens": u.completion_tokens or 0, "cache_read_tokens": cached, "cache_write_tokens": 0}


def _reasoning(delta) -> str:
    extra = delta.model_extra or {}
    return extra.get("reasoning_content") or extra.get("reasoning") or ""


class OpenAICompatProvider:
    name = "openai"

    def __init__(self, base_url: str | None = None, api_key: str | None = None,
                 client: openai.AsyncOpenAI | None = None):
        try:
            # a local server needs no key, but the SDK wants one
            self.client = client or openai.AsyncOpenAI(base_url=base_url, api_key=api_key or "none")
        except openai.OpenAIError as e:
            raise ProviderError(f"[no_key] {e}\nNext: set the provider's key_env variable, then restart qtless-server") from e

    async def aclose(self):
        """Close the HTTP client; the chat makes a provider per turn and closes it after."""
        await self.client.close()

    async def stream(self, system, messages, tools, settings):
        text, calls, reason = [], {}, None
        try:
            s = await self.client.chat.completions.create(**request(system, messages, tools, settings))
            async for chunk in s:
                if chunk.usage:
                    yield usage(chunk.usage)
                for ch in chunk.choices:
                    d = ch.delta
                    if d is not None:
                        if think := _reasoning(d):
                            yield {"type": "thinking", "text": think}
                        if d.content:
                            text.append(d.content)
                            yield {"type": "text_delta", "text": d.content}
                        for tc in d.tool_calls or []:
                            c = calls.setdefault(tc.index, {"id": None, "name": "", "arguments": ""})
                            c["id"] = c["id"] or tc.id
                            if tc.function is not None:
                                c["name"] += tc.function.name or ""
                                c["arguments"] += tc.function.arguments or ""
                    reason = ch.finish_reason or reason
        except openai.AuthenticationError:
            yield _error("[no_key] the server did not accept the key",
                         "set the provider's key_env variable, then restart qtless-server")
            return
        except openai.RateLimitError:
            yield _error("[rate_limited] the server is limiting requests", "wait a minute and send again")
            return
        except openai.NotFoundError as e:
            yield _error(f"[api_error] 404: {e.message}", "check the model name and base_url in ai.toml")
            return
        except openai.APIStatusError as e:
            if e.status_code in (400, 413) and any(w in str(e.message).lower() for w in TOO_LONG):
                yield _error(f"[too_long] the chat no longer fits the model's context window ({e.message})",
                             "start a new chat, or set a larger context for the model's server")
                return
            yield _error(f"[api_error] {e.status_code}: {e.message}", "send again; if it repeats, check the server")
            return
        except (openai.APIConnectionError, httpx2.TransportError):
            yield _error("[network] cannot reach the model's server", "check that it runs and its base_url, then send again")
            return
        except openai.OpenAIError as e:
            yield _error(f"[api_error] {type(e).__name__}: {e}", "send again; if it repeats, check the server")
            return
        content = [{"type": "text", "text": "".join(text)}] if text else []
        for _, c in sorted(calls.items()):
            try:
                args = json.loads(c["arguments"] or "{}")
            except ValueError:
                yield _error("[bad_output] the model's tool input was not valid JSON", "send again")
                return
            if not isinstance(args, dict):
                yield _error("[bad_output] the model's tool input was not an object", "send again")
                return
            cid = c["id"] if c["id"] and TOOL_ID.match(c["id"]) else f"call_{uuid.uuid4().hex[:24]}"
            content.append({"type": "tool_use", "id": cid, "name": c["name"], "input": args})
        if calls and reason in (None, "stop"):  # some servers end a call with tool calls as "stop"
            reason = "tool_calls"
        yield {"type": "message", "content": content}
        yield {"type": "stop", "reason": STOPS.get(reason, reason or "end_turn"), "category": None}


def _error(message: str, next_step: str) -> dict:
    return {"type": "error", "message": f"{message}\nNext: {next_step}"}
