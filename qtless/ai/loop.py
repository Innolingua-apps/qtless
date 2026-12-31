"""The agent loop: a model call, the tool calls it asks for, again,
until the model stops, the person stops the turn, a check before a call says no, or the call
limit is reached.

It emits the chat page's events through `emit`, plus "thinking" and one "usage" per model call
(for the spend rows) when the call ends, however it ends: a stopped or failed call reports the
tokens it was billed for so far, and hands every message it adds to the transcript to `append`, in order: the
assistant's message, then one user message with all of its tool results. Every tool_use gets
its tool_result, also when the turn is stopped, refused or cut off, so the transcript can always
be continued. Parallel tool calls run one after another (they share the GPU). With a `window` each
call sends the transcript shortened to fit the model's context window, with a "notice" event when
more is left out; a call the API still finds too long is shortened again
and made once more."""
from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import anyio

from ..jobs import JobControl, job_control
from .providers import Provider, Settings
from .spend import USAGE_KEYS
from .window import Window

MAX_CALLS = 50
STOPPED = "[stopped] not run or not finished: the person stopped the turn"
EARLY = "[provider] the model call ended early, without saying why it stopped; send again"
UNANSWERED = "[stopped] not run or not finished: the turn ended without its result (the server stopped)"


@dataclass
class Stop:
    """The page's Stop, set from another thread: `turn` ends the turn; `job.cancel` stops only the
    running simulation, and the model hears of it as a [cancelled] tool error."""
    turn: threading.Event = field(default_factory=threading.Event)
    job: JobControl = field(default_factory=JobControl)


def result_text(data) -> str:
    return data if isinstance(data, str) else json.dumps(data, default=str)


def answered(history: list[dict]) -> list[dict]:
    """`history` with a filler result for every tool call no message answers, as the API requires.
    Only a server that stopped mid-turn leaves one; the store keeps the history as it was."""
    out = []
    for k, m in enumerate(history):
        out.append(m)
        uses = [b["id"] for b in m["content"] if b["type"] == "tool_use"] if m["role"] == "assistant" else []
        nxt = history[k + 1] if k + 1 < len(history) else None
        have = {b.get("tool_use_id") for b in nxt["content"]} if nxt and nxt["role"] == "user" else set()
        missing = [{"type": "tool_result", "tool_use_id": u, "content": UNANSWERED, "is_error": True}
                   for u in uses if u not in have]
        if missing:
            out.append({"role": "user", "content": missing})  # the adapter merges it with the next one
    return out


def _now() -> float:
    return round(time.time(), 3)


def _num(x):
    return int(x) if isinstance(x, float) and x.is_integer() else x


@dataclass
class AgentLoop:
    provider: Provider
    tools: object  # specs() and async call(name, arguments, progress=), as tools.Registry
    settings: Settings
    system: str
    before_call: Callable[[], str | None] | None = None  # a message here ends the turn before a call (caps)
    max_calls: int = MAX_CALLS
    window: Window | None = None  # the conversation's, kept from turn to turn

    def tool_list(self) -> list[dict]:
        return [{"name": s.name, "description": s.description, "input_schema": s.parameters}
                for s in self.tools.specs()]

    async def run(self, history: list[dict], emit, append, stop: Stop) -> dict:
        """One turn on `history`, which ends with the person's message."""
        state = {"calls": 0, "stopped": False, "usage": dict.fromkeys(USAGE_KEYS, 0), "call_usage": None}
        batch: dict = {}  # the tool calls being answered: {"uses", "results"}
        job_control.set(stop.job)
        cut = {"stop": False}  # set only when the Stop ended the turn, not when it lands after its end
        async with anyio.create_task_group() as tg:
            async def watch():
                while not stop.turn.is_set():
                    await anyio.sleep(0.05)
                cut["stop"] = not tg.cancel_scope.cancel_called  # not when the turn had already ended
                tg.cancel_scope.cancel()

            tg.start_soon(watch)
            await self._turn(answered(history), emit, append, state, batch)
            tg.cancel_scope.cancel()
        state["stopped"] = cut["stop"]
        self._usage(state, emit)  # a call the Stop cut short
        if batch:
            self._answer(batch["uses"], batch["results"], STOPPED, emit, append)
        del state["call_usage"]
        return state

    async def _turn(self, msgs, emit, append, state, batch):
        tools = self.tool_list()
        while True:
            why = self.before_call() if self.before_call else None
            if why is None and state["calls"] >= self.max_calls:
                why = f"[limit] this turn made {self.max_calls} model calls; send a message to go on"
            if why:
                emit({"type": "error", "message": why})
                return
            state["calls"] += 1
            message, end, sent, again = None, {"reason": "end_turn"}, msgs, False
            if self.window is not None:
                note = self.window.fit(self.system, tools, msgs)
                if note:
                    emit({"type": "notice", "message": note})
                sent = self.window.view(msgs)
            try:
                async for ev in self.provider.stream(self.system, sent, tools, self.settings):
                    kind = ev["type"]
                    if kind in ("text_delta", "thinking"):
                        emit(ev)
                    elif kind == "message":
                        message = {"role": "assistant", "content": ev["content"]}
                    elif kind == "usage":
                        state["call_usage"] = ev  # the call so far; the last one counts
                    elif kind == "stop":
                        end = ev
                    elif kind == "error":
                        self._usage(state, emit)
                        if self._shorten(ev, tools, msgs, emit, state) or self._resend(ev, emit, state):
                            again = True
                            break
                        emit(ev)
                        return
                else:
                    state.pop("shortened", None)
                    state.pop("resent", None)
            except Exception:
                self._usage(state, emit)
                raise
            if again:
                continue  # shortened after a [too_long], or a [bad_output]: the same call again
            if self.window is not None and state["call_usage"] is not None:
                self.window.measured(self.window.chars(self.system, tools, msgs), state["call_usage"])
            self._usage(state, emit)
            if message is None:
                emit({"type": "error", "message": "[provider] the model call ended without a message"})
                return
            early = end.get("reason") is None  # the stream ended before the model said why it stopped
            if message["content"]:  # the API refuses an empty assistant message: keep it out
                append(message)
                msgs.append(message)
            for b in message["content"]:
                if b["type"] == "text" and b["text"].strip():
                    emit({"type": "text", "text": b["text"]})
            uses = [b for b in message["content"] if b["type"] == "tool_use"]
            if early:
                self._answer(uses, [], "[provider] not run: the model call ended early", None, append)
                emit({"type": "error", "message": EARLY})
                return
            if end.get("reason") == "refusal":
                self._answer(uses, [], "[refused] not run: the model declined the request", None, append)
                emit({"type": "error", "message": "[refused] the model declined this request "
                                                  f"({end.get('category') or 'no category given'}); its reply stays "
                                                  "in this chat, so use Retry on your message to send it again "
                                                  "or rephrase it"})
                return
            if end.get("reason") == "max_tokens":
                self._answer(uses, [], "[cut off] not run: the reply reached its length limit", None, append)
                emit({"type": "error", "message": "[cut off] the reply reached its length limit (max_tokens); "
                                                  "ask for a shorter answer or split the task"})
                return
            if not uses:
                return
            batch.update(uses=uses, results=[])
            for u in uses:
                emit({"type": "tool_call", "id": u["id"], "name": u["name"], "input": u["input"], "at": _now()})
            for u in uses:
                res = await self._call(u, emit)
                batch["results"].append(res)
                emit({"type": "tool_result", "id": u["id"], "text": res["content"], "error": res["is_error"],
                      "at": _now()})
            msgs.append(self._answer(uses, batch["results"], "", None, append))
            batch.clear()

    def _shorten(self, ev, tools, msgs, emit, state) -> bool:
        """After a [too_long] error: a smaller window, the transcript cut to it, and True to make
        the call again; once per call, and only when something more could be left out."""
        if self.window is None or not ev["message"].startswith("[too_long]") or state.get("shortened"):
            return False
        self.window.tokens = int(min(self.window.tokens, self.window.size(self.system, tools, msgs)) * 0.8)
        note = self.window.fit(self.system, tools, msgs, force=True)
        if not note:
            return False
        state["shortened"] = True
        state["calls"] -= 1  # the refused call made nothing
        emit({"type": "notice", "message": note})
        return True

    @staticmethod
    def _resend(ev, emit, state) -> bool:
        """After a [bad_output] error (tool input that did not parse): True to make the call
        again, once per call. The failed call counts: it was billed."""
        if not ev["message"].startswith("[bad_output]") or state.get("resent"):
            return False
        state["resent"] = True
        emit({"type": "notice", "message": ev["message"].split("\n")[0] + "; sending the call again"})
        return True

    @staticmethod
    def _usage(state, emit):
        """Emit the current call's usage once, and add it to the turn's."""
        ev, state["call_usage"] = state["call_usage"], None
        if ev is not None:
            u = {k: int(ev.get(k) or 0) for k in USAGE_KEYS}
            for k in USAGE_KEYS:
                state["usage"][k] += u[k]
            emit({"type": "usage", **u})

    async def _call(self, use, emit) -> dict:
        def progress(done, total):
            emit({"type": "progress", "done": _num(done), "total": _num(total)})

        try:
            r = await self.tools.call(use["name"], use.get("input") or {}, progress=progress)
            text, error = (result_text(r.data), False) if r.ok else (r.error, True)
        except Exception as e:  # noqa: BLE001 - the registry turns tool failures into results; this guards it
            text, error = f"[internal_error] {type(e).__name__}: {e}", True
        return {"type": "tool_result", "tool_use_id": use["id"], "content": text, "is_error": error}

    @staticmethod
    def _answer(uses, results, filler, emit, append) -> dict | None:
        """The user message answering `uses`: `results` first, `filler` errors for the rest (also
        emitted, so the page closes their cards). None when there is nothing to answer."""
        if not uses:
            return None
        rest = [{"type": "tool_result", "tool_use_id": u["id"], "content": filler, "is_error": True}
                for u in uses[len(results):]]
        if emit is not None:
            for r in rest:
                emit({"type": "tool_result", "id": r["tool_use_id"], "text": filler, "error": True, "at": _now()})
        message = {"role": "user", "content": list(results) + rest}
        append(message)
        return message
