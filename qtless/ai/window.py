"""Fitting a chat into the model's context window.

Each model call sends the whole transcript, so a long chat (big tool results, many turns) would
outgrow the window and every later send would fail. A `Window` estimates the request's size in
tokens (characters over a characters-per-token ratio, measured from each call's usage) and, when
it passes HIGH of the window, shortens what is sent until it is under LOW: first the old tool
results become a short stub, oldest first, then whole old turns are left out. The stored
transcript is never changed; only the request is.

The cut points only move forward, and only when the request outgrows HIGH, so the requests in
between keep the same prefix and the prompt cache keeps working. The conversation keeps its
Window from turn to turn; a new one (after a restart or a model switch) recomputes the cut once.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

CONTEXT = {"anthropic": 200_000, "bedrock": 200_000, "openai": 32_768}  # tokens, when ai.toml gives no `context`
HIGH, LOW = 0.75, 0.5  # shorten past HIGH of the window, down to LOW
RECENT = 4  # the last messages are always sent in full
STUB_MIN = 400  # tool results shorter than this are kept
TRIMMED = ("[trimmed] this tool result ({n} characters) was left out to keep the chat within the model's "
           "context window; call the tool again if you need it")
LEFT_OUT = "[Earlier messages of this chat were left out to keep it within the model's context window.]"


def _chars(x) -> int:
    return len(x) if isinstance(x, str) else len(json.dumps(x, default=str))


def _is_person(m: dict) -> bool:
    """A message from the person (a turn starts there), not one that only answers tool calls."""
    return m["role"] == "user" and any(b.get("type") != "tool_result" for b in m["content"])


@dataclass
class Window:
    tokens: int  # the model's context window
    trim: int = 0  # tool results in the messages before this index are sent as stubs
    drop: int = 0  # the messages before this index are left out
    ratio: float = 3.0  # characters per token; low at first, so the estimate errs on the large side
    model: str = ""  # the model it was made for; another model gets a new Window

    def view(self, msgs: list[dict]) -> list[dict]:
        """The messages as sent: the old tool results stubbed, the old turns left out."""
        out = []
        for i, m in enumerate(msgs[self.drop:], self.drop):
            if i < self.trim and m["role"] == "user":
                m = {**m, "content": [_stub(b) for b in m["content"]]}
            out.append(m)
        if self.drop and out:
            out[0] = {**out[0], "content": [{"type": "text", "text": LEFT_OUT}] + list(out[0]["content"])}
        return out

    def chars(self, system: str, tools: list, msgs: list[dict]) -> int:
        return _chars(system) + _chars(tools) + _chars(self.view(msgs))

    def size(self, system: str, tools: list, msgs: list[dict]) -> int:
        """The request's estimated size in tokens."""
        return int(self.chars(system, tools, msgs) / self.ratio)

    def measured(self, chars: int, usage: dict):
        """Learn the ratio from a call's usage: what its prompt cost in tokens."""
        tokens = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_read_tokens", "cache_write_tokens"))
        if tokens >= 1000:  # small prompts say little about the ratio
            self.ratio = max(1.0, chars / tokens)

    def fit(self, system: str, tools: list, msgs: list[dict], force: bool = False) -> str | None:
        """Move the cut points forward when the request passes HIGH (or with `force`) until it is
        under LOW; a line for the person when anything more was left out, else None."""
        target, last = LOW * self.tokens, max(0, len(msgs) - RECENT)
        if self.trim > last or self.drop > last:  # a retry took messages away: work the cut out again
            self.trim = self.drop = 0
        if not force and self.size(system, tools, msgs) <= HIGH * self.tokens:
            return None
        before = (self.trim, self.drop)
        while self.trim < last and self.size(system, tools, msgs) > target:
            self.trim += 1
        starts = [i for i, m in enumerate(msgs) if _is_person(m) and self.drop < i <= last]
        for i in starts:
            if self.size(system, tools, msgs) <= target:
                break
            self.drop, self.trim = i, max(self.trim, i)  # a turn's start, so the request starts with the person
        if (self.trim, self.drop) == before:
            return None
        what = "earlier turns and tool results" if self.drop > before[1] else "older tool results"
        return (f"This chat is long, so {what} are now left out of what the model sees (about "
                f"{self.size(system, tools, msgs):,} of {self.tokens:,} tokens are sent). The chat itself keeps them.")


def _stub(b: dict) -> dict:
    if b.get("type") != "tool_result" or _chars(b.get("content")) < STUB_MIN:
        return b
    return {**b, "content": TRIMMED.format(n=_chars(b.get("content")))}
