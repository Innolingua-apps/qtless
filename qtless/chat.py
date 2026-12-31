"""Conversations with a model over the qtless tools.

Each turn runs the agent loop (qtless/ai) over the conversation's stored transcript,
with the qtless tools called in process. The events for the web page:

  {"type": "text_delta", "text"}                   words as they stream (not saved; the "text" follows)
  {"type": "thinking", "text"}                     the model's reasoning summary (not saved)
  {"type": "text", "text"}                         the model's words, whole
  {"type": "tool_call", "id", "name", "input", "at"}       a tool call
  {"type": "tool_result", "id", "text", "error", "at"}     its reply; `at` (epoch seconds) times the call
  {"type": "progress", "done", "total"}            the running job
  {"type": "done", "seconds", "cost_usd", "turns", "stopped"}   turns: model calls; cost_usd: the
                                                   turn's price, null when a model has none
  {"type": "error", "message"}
  {"type": "notice", "message"}                    more of a long chat is left out of what the model sees

Every conversation is a project: the model is told to pass it to run, sweep and optimize.
Conversations are saved in the store: each turn's message, its events (all but the live
ones), its part of the transcript (the messages the model sees, append-only) and a spend row
per model call, so a chat reopens after a restart. The first message can create the chat; its
title and project name come from that message. A retry or an edit marks the last turn
superseded; its messages stay in the store and leave the transcript.

In the circuit editor a message carries the editor's QASM; when it differs from the
last one sent in the conversation it is put in front of the message (`with_editor`), so the
model sees what is on the person's screen without the page repeating an unchanged circuit.
Each turn runs in a thread of its own and buffers its events in a `Live`: the page that
sent the message follows it, and a page that went away (a reload, another tab) can follow it again
from the start; a turn stops only when asked to.

In the IDE a message carries a snapshot of the notebook instead: its outline
(`outline.notebook_outline`) goes in front of the message when it differs from the last one sent.
Such a chat also gets the notebook tools (`proposals.py`), answering from the latest snapshot,
and a message reports what the person did with earlier proposals.

A message can also carry attached files: each goes in front of it as a fenced block named
after the file, and the turn saves an `attachment` event with its name and size.

Internal: not part of the public surface (see qtless/__init__.py); it may change between versions.
"""
from __future__ import annotations

import importlib.util
import os
import queue
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import anyio

from . import tools
from .ai.config import KEYLIKE, Config, ConfigError, load_config
from .ai.loop import AgentLoop, Stop
from .ai.providers import ProviderError, Settings, for_model
from .ai.spend import day_starts, over_cap, price
from .ai.window import CONTEXT, Window
from .outline import notebook_outline
from .proposals import NotebookTools, with_reports

LIVE = ("text_delta", "thinking", "progress")  # events the page shows while they happen; not saved
EDITOR_MAX_CHARS = 20_000  # a larger editor circuit is described, not sent
ATTACH_MAX = 4
ATTACH_MAX_CHARS = 100_000
ATTACH_TYPES = {".qasm": "qasm", ".json": "json", ".txt": ""}
SYSTEM = (
    "You are a research partner for quantum algorithms, working with a person through the qtless "
    "simulator tools. This conversation is the qtless project {project!r}: pass project={project!r} to "
    "run, sweep and optimize so every result is recorded there, and use project_note for questions and "
    "conclusions. For exact reference values (MaxCut optimum, ground energy) and approximation ratios, "
    "call baseline rather than deriving them by hand. To search for better circuit recipes, propose them "
    "with candidate_add, score them with evaluate and read the ranking with leaderboard. Compare like with "
    "like: only evaluations of the same suite, split, p and protocol are comparable, so never set a dev "
    "score against a held_out one or mix settings; a gap within two standard errors is not a win. "
    "Quote every number with its exactness. Keep replies short: the person sees each tool "
    "result as a card, so do not repeat raw data; full data stays in the store. A message may start "
    "with the circuit in the person's editor: \"this circuit\" means that one. The person can load "
    "any circuit you pass to a tool, or write in a ```qasm block, into their editor. In the notebook IDE "
    "a message may start with a <notebook> block instead: an outline of the open notebook, cells "
    "numbered [1], [2], ..., with the selected cell in full; \"this cell\" means the selected one. "
    "A circuit cell's symbols take the values listed on it (params); run cells use those values and a "
    "sweep varies its own param, so set values on the circuit cell rather than writing a second circuit. "
    "The page renders "
    "Markdown and LaTeX math ($...$ inline, $$...$$ on its own lines)."
)


class Live:
    """A running turn's events, kept in order so that any number of followers can read
    them from the start while the turn goes on."""

    def __init__(self):
        self.events: list[dict] = []
        self.ended = False
        self._cond = threading.Condition()

    def put(self, ev: dict):
        with self._cond:
            self.events.append(ev)
            self._cond.notify_all()

    def end(self):
        with self._cond:
            self.ended = True
            self._cond.notify_all()

    def follow(self):
        """Every event from the first, waiting for more until the turn ends."""
        k = 0
        while True:
            with self._cond:
                while k == len(self.events) and not self.ended:
                    self._cond.wait()
                batch, ended = self.events[k:], self.ended
            k += len(batch)
            yield from batch
            if ended and k == len(self.events):
                return


def qualified(cfg, name: str | None) -> str:
    """"provider:model" for a name ai.toml knows: a chat keeps its provider, since two may list
    the same model (another workspace, another bill)."""
    p, model = cfg.model_for(name)
    return f"{p.name}:{model}"


@dataclass
class Conversation:
    id: str
    project: str
    home: str  # the store; the tools' QTLESS_HOME
    model: str = Config().default
    title: str = ""
    provider: object | None = None  # None: the model's provider, made for each turn
    editor_sent: str | None = None  # the editor QASM the model has seen last
    notebook_sent: str | None = None  # the notebook outline the model has seen last
    notebook: dict | None = None  # the latest notebook snapshot; the notebook tools read it
    lock: threading.Lock = field(default_factory=threading.Lock)
    live: Live | None = None  # the latest turn's events
    stop: Stop | None = None  # the running turn's Stop
    window: Window | None = None  # what of the transcript fits the model's context window

    def cancel(self) -> str:
        """Stop the running job if there is one (it is stored as a stopped run and the model is
        told); otherwise stop the turn."""
        st = self.stop
        if st is None or not self.lock.locked():
            return "nothing"
        if st.job.running:
            st.job.cancel.set()
            return "job"
        st.turn.set()
        return "turn"

    def start(self, message: str, editor: str | None = None, replace: bool = False,
              attachments: list[dict] | None = None, notebook: dict | None = None,
              reports: list | None = None, model: str | None = None) -> Live:
        """Run one turn in a thread of its own; returns its events to follow. A page that
        stops following does not stop the turn; `cancel` does."""
        live = Live()
        if self.lock.locked():
            live.put({"type": "error", "message": "a turn is already running in this conversation"})
            live.end()
            return live
        files = None if attachments is None else check_attachments(attachments)  # ValueError here, not in the thread
        self.live = live

        def run():
            try:
                for ev in self.send(message, editor, replace, files, notebook, reports, model):
                    live.put(ev)
            except Exception as e:  # noqa: BLE001 -- the page must hear of it and the turn must end
                live.put({"type": "error", "message": f"{type(e).__name__}: {e}"})
            finally:
                live.end()

        threading.Thread(target=run, daemon=True, name=f"chat-{self.id[:8]}").start()
        return live

    def send(self, message: str, editor: str | None = None, replace: bool = False,
             attachments: list[dict] | None = None, notebook: dict | None = None, reports: list | None = None,
             model: str | None = None):
        """Run one turn; yields events (dicts) until it ends. `editor` is the circuit editor's
        QASM when the message comes from the editor page. With `replace` the turn takes the
        place of the last one (retry or edit), continuing from the transcript before it.
        `attachments` are files ({name, text}) put in front of the message; a replaced
        turn without them keeps the files of the turn it replaces. `notebook` is the IDE's
        notebook snapshot, sent as its outline; `reports` say what the person did with
        earlier proposals. A `model` other than the chat's switches the chat to it from
        this turn on."""
        files = None if attachments is None else check_attachments(attachments)
        if not self.lock.acquire(blocking=False):
            yield {"type": "error", "message": "a turn is already running in this conversation"}
            return
        from .store import Store

        store = Store(self.home)  # this thread's connection; the turn runs in the request's thread
        self.stop, events = Stop(), None
        try:
            if model:
                try:
                    model = qualified(load_config(), model)
                except ConfigError as e:
                    yield {"type": "error", "message": str(e)}
                    return
            if replace:
                try:
                    old = store.supersede_last_turn(self.id)
                    if files is None:
                        files = [{"name": e["name"], "text": e.get("text", "")}
                                 for t in store.chat_turns(self.id, include_superseded=True) if t["turn"] == old["turn"]
                                 for e in t["events"] if e["type"] == "attachment"]
                except ValueError as e:
                    yield {"type": "error", "message": str(e)}
                    return
                self.editor_sent = self.notebook_sent = None  # the replaced turn may have been the one that sent it
            if model and model != self.model:  # after the retry's check: a failed retry keeps the model
                store.update_chat(self.id, model=model)
                self.model = model
            files = files or []
            turn = store.start_turn(self.id, message)
            prompt = with_attachments(message, files)
            for f in files:
                store.add_chat_event(self.id, turn, {"type": "attachment", "name": f["name"], "bytes": len(f["text"]),
                                                     "text": f["text"]})
            if editor is not None and editor != self.editor_sent:
                prompt, self.editor_sent = with_editor(prompt, editor), editor
                store.add_chat_event(self.id, turn, {"type": "editor", "lines": len(editor.strip().splitlines())})
            if reports:
                prompt = with_reports(prompt, reports)
                store.add_chat_event(self.id, turn, {"type": "proposals", "reports": reports[:20]})
            if notebook is not None:
                self.notebook = notebook
                outline = notebook_outline(notebook)
                if outline != self.notebook_sent:
                    prompt, self.notebook_sent = f"{outline}\n\n{prompt}", outline
                    store.add_chat_event(self.id, turn, {"type": "notebook", "cells": len(notebook.get("cells") or [])})
            store.add_chat_message(self.id, turn, "user", [{"type": "text", "text": prompt}])
            events = self._turn(store, turn)
            for ev in events:
                if ev["type"] not in LIVE:
                    store.add_chat_event(self.id, turn, ev)
                yield ev
        finally:
            if events is not None:
                events.close()  # a caller that stopped reading: the turn stops before the lock goes
            store.close()
            self.stop = None
            self.lock.release()

    def _turn(self, store, turn: int):
        """Runs the agent loop in a thread of its own (it is async) and yields its events; the
        transcript and spend rows are written here, by the store's own thread, in order.
        Before every model call the caps are checked against the store's totals for the day and
        month of that moment (other chats' spend included) plus this turn's calls that are priced
        but not yet written."""
        t0 = time.perf_counter()
        try:
            cfg = load_config()
            entry, model_id = cfg.model_for(self.model)
            settings = Settings(model=model_id, effort=cfg.effort)
            if importlib.util.find_spec("mcp") is None:  # the tool registry is built on mcp's Tool
                raise ProviderError("[no_tools] the chat's tools need the mcp package\n"
                                    "Next: uv sync --extra mcp (with the extras you already use; "
                                    "pip: pip install 'qtless[ai,mcp]')")
            made = self.provider is None  # a provider made for this turn is closed at its end
            provider = self.provider or for_model(self.model, cfg)
        except (ProviderError, ConfigError) as e:
            yield {"type": "error", "message": str(e)}
            yield {"type": "done", "seconds": 0.0, "cost_usd": None, "turns": 0, "stopped": False}
            return
        cost = {"usd": 0.0, "unknown": False, "calls": 0, "unwritten": 0.0}
        cost_lock = threading.Lock()

        def priced(ev):
            if ev["type"] == "usage":
                usd = price(settings.model, ev, cfg.prices)
                cost["calls"] += 1
                if usd is None:
                    cost["unknown"] = True
                else:
                    cost["usd"] += usd
                    with cost_lock:
                        cost["unwritten"] += usd
                ev = {**ev, "usd": usd}
            q.put(("event", ev))

        def caps():
            from .store import Store

            with cost_lock:  # read first: a row written meanwhile is counted twice, never missed
                extra = cost["unwritten"]
            with Store(self.home) as s:
                t = s.spend_totals(*day_starts())
            return over_cap(t["today"] + extra, t["month"] + extra, cfg)

        registry = NotebookTools(tools.registry, self.notebook) if self.notebook else tools.registry
        if self.window is None or self.window.model != settings.model:
            self.window = Window(entry.context or CONTEXT[entry.kind], model=settings.model)
        loop = AgentLoop(provider, registry, settings, SYSTEM.format(project=self.project), before_call=caps,
                         window=self.window)
        history, stop, root = store.chat_messages(self.id), self.stop, Path(self.home).resolve()
        q: queue.Queue = queue.Queue()
        outcome: dict = {}

        async def run():
            try:
                return await loop.run(history, priced, lambda m: q.put(("message", m)), stop)
            finally:
                if made and hasattr(provider, "aclose"):
                    with anyio.CancelScope(shield=True):
                        try:
                            await provider.aclose()
                        except Exception:  # noqa: BLE001 -- closing is best effort; the turn's outcome stands
                            pass

        def work():
            try:
                tools.circuit_root.set(root)
                tools.review_channel.set("chat")  # this thread's turn: search reviews say so
                outcome.update(anyio.run(run))
            except BaseException as e:  # noqa: BLE001 -- the page must hear of it and the turn must end
                while len(getattr(e, "exceptions", ())) == 1:  # the task group's wrapping
                    e = e.exceptions[0]
                q.put(("event", {"type": "error", "message": f"{type(e).__name__}: {e}"}))
            finally:
                q.put(None)

        def book(kind, x):
            """Write a message or a call's spend to the store; any other event is the page's."""
            if kind == "message":
                store.add_chat_message(self.id, turn, x["role"], x["content"],
                                       settings.model if x["role"] == "assistant" else None)
            elif x["type"] == "usage":
                store.add_spend(self.id, turn, provider.name, settings.model, x, x["usd"])
                with cost_lock:
                    cost["unwritten"] -= x["usd"] or 0
            else:
                return x
            return None

        threading.Thread(target=work, daemon=True, name=f"loop-{self.id[:8]}").start()
        ended = False
        try:
            while (item := q.get()) is not None:
                if (ev := book(*item)) is not None:
                    yield ev
            ended = True
        finally:
            if not ended:  # closed early: stop the turn and keep its transcript and spend whole
                stop.job.cancel.set()
                stop.turn.set()
                while (item := q.get()) is not None:
                    book(*item)
        turn_cost = None if cost["unknown"] or not cost["calls"] else round(cost["usd"], 6)
        yield {"type": "done", "seconds": round(time.perf_counter() - t0, 1), "cost_usd": turn_cost,
               "turns": outcome.get("calls", 0), "stopped": bool(outcome.get("stopped"))}


def with_editor(message: str, qasm: str) -> str:
    """The message with the editor's circuit in front of it."""
    if not qasm.strip():
        head = "[The person's circuit editor is now empty.]"
    elif len(qasm) > EDITOR_MAX_CHARS:
        head = (f"[The person's circuit editor holds a circuit of {len(qasm)} characters, too large to "
                f"include here; ask them for a file if you need it.]")
    else:
        head = f"[The person's circuit editor now holds:]\n```qasm\n{qasm.rstrip()}\n```"
    return f"{head}\n\n{message}"


def check_attachments(files) -> list[dict]:
    """Attached files as [{name, text}], names cut to the file name; ValueError past the limits."""
    if not files:
        return []
    if not isinstance(files, list):
        raise ValueError("attachments must be a list of {name, text}")
    if len(files) > ATTACH_MAX:
        raise ValueError(f"at most {ATTACH_MAX} attached files")
    out = []
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("text"), str):
            raise ValueError("each attached file needs a name and its text")
        name = re.split(r"[\\/]", str(f.get("name") or ""))[-1].strip()[:100] or "file.txt"
        if Path(name).suffix.lower() not in ATTACH_TYPES:
            raise ValueError(f"{name}: attach .qasm, .json or .txt files")
        if len(f["text"]) > ATTACH_MAX_CHARS:
            raise ValueError(f"{name}: an attached file can have at most 100 kB")
        out.append({"name": name, "text": f["text"]})
    return out


def with_attachments(message: str, files: list[dict]) -> str:
    """The message with each attached file in front of it, as a fenced block named after it."""
    blocks = [f"[Attached file {f['name']}:]\n```{ATTACH_TYPES[Path(f['name']).suffix.lower()]}\n"
              f"{f['text'].rstrip()}\n```" for f in files]
    return "\n\n".join(blocks + [message])


TITLE_CHARS = 60


def title_from(message: str) -> str:
    """A chat's title: the first line of its first message, shortened."""
    line = " ".join((message.strip().splitlines() or [""])[0].split())
    return (line[:TITLE_CHARS - 1].rstrip() + "…") if len(line) > TITLE_CHARS else (line or "New chat")


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-")
    return s or "chat"


class Chats:
    """The server's conversations, by id: in memory while open, saved in the store."""

    def __init__(self, home: str | None = None, provider=None):
        from .ai.fake import scripted
        from .store import default_home

        self.home = str(Path(home) if home else default_home())
        if Path(self.home).resolve() != default_home().resolve():
            raise ValueError(f"the chat tools record runs in QTLESS_HOME ({default_home()}); "
                             f"chats in {self.home} would not see them")
        fake = os.environ.get("QTLESS_AI_FAKE")
        self.provider = provider or (scripted(fake) if fake else None)
        self._by_id: dict[str, Conversation] = {}
        self._lock = threading.Lock()

    def _store(self):
        from .store import Store

        return Store(self.home)

    def new(self, project: str | None = None, model: str | None = None, title: str | None = None,
            first_message: str = "") -> Conversation:
        """A saved conversation. Without a project, one is named after the title (made unique);
        without a title, it comes from the first message. `model` is a name ai.toml knows (None:
        its default); the chat keeps "provider:model". A name ai.toml cannot resolve is kept
        as given: the turn reports why it cannot run."""
        try:
            model = qualified(load_config(), model)
        except ConfigError:  # kept as given (shortened), unless it looks like a pasted key
            model = (model or "").strip()[:100]
            if not model or KEYLIKE.search(model):
                try:
                    model = qualified(load_config(), None)
                except ConfigError:
                    model = Config().default
        title = (title or "").strip() or title_from(first_message)
        project = (project or "").strip()
        with self._store() as s:
            names = {p["name"] for p in s.projects()}
            if not project:
                base = project = slug(title)
                k = 2
                while project in names:
                    project, k = f"{base}-{k}", k + 1
            s.ensure_project(project)
            c = Conversation(uuid.uuid4().hex, project, self.home, model, title=title, provider=self.provider)
            s.create_chat(c.id, project, title, model)
        with self._lock:
            self._by_id[c.id] = c
        return c

    def get(self, cid: str) -> Conversation:
        """An open conversation, or a saved one reopened (its next turn continues the stored transcript)."""
        with self._lock:
            c = self._by_id.get(cid)
            if c is not None:
                return c
            with self._store() as s:
                row = s.chat(cid)  # KeyError when unknown
            c = Conversation(row["id"], row["project"], self.home, row["model"], title=row["title"],
                             provider=self.provider)
            self._by_id[cid] = c
            return c

    def list(self) -> list[dict]:
        with self._store() as s:
            return s.chats()

    def history(self, cid: str) -> dict:
        """The chat and its turns (message and events), for the page to redraw it, and whether a
        turn is running, to follow with `attach`. That is read first: a turn that ends
        meanwhile is still there to attach to."""
        with self._lock:
            c = self._by_id.get(cid)
        running = c is not None and c.live is not None and not c.live.ended
        with self._store() as s:
            chat = s.chat(cid)
            turns = s.chat_turns(cid)
        for t in turns:
            for e in t["events"]:
                if e["type"] == "attachment":
                    e.pop("text", None)  # the page shows the file's name; the text stays in the store
        return {"chat": chat, "turns": turns, "running": running}

    def rename(self, cid: str, title: str) -> dict:
        title = " ".join(title.split())[:200]
        if not title:
            raise ValueError("a title cannot be empty")
        with self._store() as s:
            s.update_chat(cid, title=title)
        with self._lock:
            if cid in self._by_id:
                self._by_id[cid].title = title
        return {"id": cid, "title": title}

    def delete(self, cid: str):
        with self._lock:
            c = self._by_id.get(cid)
            if c is not None and c.lock.locked():
                raise ValueError("this conversation has a turn running; stop it first")
            with self._store() as s:
                s.delete_chat(cid)
            self._by_id.pop(cid, None)
