"""Claude through the official anthropic SDK.

One streamed call per model turn: adaptive thinking with summaries, the chat's effort, the
tools, the system prompt and the conversation cached, no model fallback. The assistant message
goes to the transcript as the API returned it (`to_dict`: only the fields the API set, so
thinking blocks and their signatures come back unchanged). Messages of one role in a row are
merged on the way out (a stopped call leaves the person's message unanswered). Failures become
an `error` event "[code] message\\nNext: ..."; the SDK's own retries (408, 409, 429, 5xx, lost
connections) are the only ones."""
from __future__ import annotations

import logging

import anthropic
import httpx2

from .providers import ProviderError, Settings

log = logging.getLogger(__name__)

CACHE = {"type": "ephemeral"}


def merged(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + list(m["content"])}
        else:
            out.append({"role": m["role"], "content": list(m["content"])})
    return out


def request(system: str, messages: list[dict], tools: list[dict], settings: Settings) -> dict:
    """The messages.stream arguments for one call."""
    out = [{**t, "eager_input_streaming": True} for t in tools]
    if out:
        out[-1] = {**out[-1], "cache_control": CACHE}
    r = {"model": settings.model, "max_tokens": settings.max_tokens,
         "system": [{"type": "text", "text": system, "cache_control": CACHE}],
         "messages": merged(messages),
         "thinking": {"type": "adaptive", "display": "summarized"},
         "output_config": {"effort": settings.effort},
         "cache_control": CACHE}
    if out:
        r["tools"] = out
    return r


def usage(u) -> dict:
    """A usage event from the SDK's usage: the call's tokens so far."""
    return {"type": "usage", "input_tokens": u.input_tokens or 0, "output_tokens": u.output_tokens or 0,
            "cache_read_tokens": u.cache_read_input_tokens or 0,
            "cache_write_tokens": u.cache_creation_input_tokens or 0}


def finish(msg) -> list[dict]:
    """The events that close a call, from the SDK's final message."""
    details = getattr(msg, "stop_details", None)
    return [{"type": "message", "content": [b.to_dict(mode="json") for b in msg.content]},
            usage(msg.usage),
            {"type": "stop", "reason": msg.stop_reason, "category": getattr(details, "category", None)}]


KEY_HOW = "set ANTHROPIC_API_KEY or run `ant auth login`, then restart qtless-server"


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, client: anthropic.AsyncAnthropic | None = None, workspace_id: str | None = None,
                 api_key: str | None = None, where: str = "the Anthropic API", how: str = KEY_HOW):
        # where/how: the service in messages and how to give it a key (Amazon Bedrock passes a client)
        self.where, self.how = where, how
        # an org-level key needs the workspace named; the SDK reads ANTHROPIC_WORKSPACE_ID only for
        # profile and federation credentials
        headers = {"anthropic-workspace-id": workspace_id} if workspace_id else None
        given = {"api_key": api_key} if api_key else {}  # none given: the SDK's own lookup
        try:
            self.client = client or anthropic.AsyncAnthropic(default_headers=headers, **given)
        except anthropic.AnthropicError as e:
            raise ProviderError(f"[no_key] {e}\nNext: save a key in AI → Settings, or set ANTHROPIC_API_KEY "
                                "or run `ant auth login`, then restart qtless-server") from e

    async def aclose(self):
        """Close the HTTP client; the chat makes a provider per turn and closes it after."""
        await self.client.close()

    async def stream(self, system, messages, tools, settings):
        stop = None  # the stop reason, once the stream has said it
        try:
            async with self.client.messages.stream(**request(system, messages, tools, settings)) as s:
                async for ev in s:
                    if ev.type in ("message_start", "message_delta"):  # billed so far, if the call stops here
                        yield usage(s.current_message_snapshot.usage)
                        if ev.type == "message_delta":
                            stop = ev.delta.stop_reason
                    elif ev.type == "content_block_delta":
                        if ev.delta.type == "text_delta":
                            yield {"type": "text_delta", "text": ev.delta.text}
                        elif ev.delta.type == "thinking_delta":
                            yield {"type": "thinking", "text": ev.delta.thinking}
                final = await s.get_final_message()
        except anthropic.AuthenticationError:
            yield _error(f"[no_key] {self.where} did not accept the key", self.how)
            return
        except anthropic.PermissionDeniedError as e:  # Bedrock: no access to the model in this region
            yield _error(f"[api_error] 403: {e.message}", f"check the key's access to {settings.model}; " + self.how)
            return
        except anthropic.RateLimitError:
            yield _error(f"[rate_limited] {self.where} is limiting requests", "wait a minute and send again")
            return
        except anthropic.APIStatusError as e:
            if e.status_code == 400 and "too long" in str(e.message).lower():  # the loop shortens the chat and retries
                yield _error(f"[too_long] the chat no longer fits the model's context window ({e.message})",
                             "start a new chat, or ask for shorter tool results")
                return
            yield _error(f"[api_error] {e.status_code}: {e.message}", "send again; if it repeats, check the status page")
            return
        except (anthropic.APIConnectionError, httpx2.TransportError):  # the latter: a drop mid-stream
            yield _error(f"[network] cannot reach {self.where}", "check the connection and send again")
            return
        except anthropic.AnthropicError as e:
            yield _error(f"[api_error] {type(e).__name__}: {e}", "send again; if it repeats, check the status page")
            return
        except TypeError as e:  # the SDK's check, at the request, that some credential is set
            if "authentication" not in str(e):
                raise
            yield _error(f"[no_key] no key for {self.where} is set", self.how)
            return
        except ValueError as e:  # tool input JSON the SDK could not parse (eager input streaming)
            why = " ".join(str(e).split()) + (f"; stop reason {stop}" if stop else "")
            log.warning("the model's tool input did not parse: %s", why)  # keep the cause: the round fails visibly, not silently
            short = why if len(why) <= 300 else why[:300] + "…"  # the SDK quotes the whole input
            yield _error(f"[bad_output] the model's tool input was not valid JSON ({short})", "send again")
            return
        except RuntimeError as e:  # Bedrock's SigV4 signing: no AWS credentials to sign with
            if "credentials" not in str(e).lower():
                raise
            yield _error(f"[no_key] {self.where}: {_masked(e)}", self.how)
            return
        except Exception as e:  # botocore's own errors (a profile that does not exist, ...)
            if not any(c.__name__ == "BotoCoreError" for c in type(e).__mro__):
                raise
            yield _error(f"[no_key] {self.where}: {_masked(e)}", self.how)
            return
        for ev in finish(final):
            yield ev


def _masked(e: BaseException) -> str:
    """An AWS error's text with anything that looks like a key left out (it names a profile, not a secret)."""
    from .config import KEYLIKE

    return KEYLIKE.sub("(not shown)", str(e))


def _error(message: str, next_step: str) -> dict:
    return {"type": "error", "message": f"{message}\nNext: {next_step}"}
