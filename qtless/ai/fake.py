"""A provider that plays scripted replies, for tests and the browser checks.

`replies` are played in order; each is a list of provider events or a function
(system, messages) -> events. Past them the `brain` (such a function) answers. An event
{"type": "hang"} waits until the turn is stopped; {"type": "sleep", "s"} waits that long.
`requests` keeps what each call was sent. `scripted(mode)` gives the server's fake for the
browser checks (QTLESS_AI_FAKE=<mode>)."""
from __future__ import annotations

import copy
import itertools
import json
import re

import anyio

_ids = itertools.count(1)


def reply(text: str = "", calls=(), stop: str | None = None, category: str | None = None,
          usage=(100, 20)) -> list[dict]:
    """The events of one model response: `text` in two deltas, then the tool calls given as
    (name, input) pairs."""
    events, content = [], []
    if text:
        h = max(1, len(text) // 2)
        events += [{"type": "text_delta", "text": part} for part in (text[:h], text[h:]) if part]
        content.append({"type": "text", "text": text})
    for name, inp in calls:
        content.append({"type": "tool_use", "id": f"toolu_{next(_ids)}", "name": name, "input": inp})
    events.append({"type": "message", "content": content})
    events.append({"type": "usage", "input_tokens": usage[0], "output_tokens": usage[1],
                   "cache_read_tokens": 0, "cache_write_tokens": 0})
    events.append({"type": "stop", "reason": stop or ("tool_use" if calls else "end_turn"), "category": category})
    return events


class FakeProvider:
    name = "fake"

    def __init__(self, replies=(), brain=None):
        self.replies = list(replies)
        self.brain = brain
        self.requests: list[dict] = []

    async def stream(self, system, messages, tools, settings):
        self.requests.append({"system": system, "messages": copy.deepcopy(messages),
                              "tools": [t["name"] for t in tools], "settings": settings})
        r = self.replies.pop(0) if self.replies else (self.brain or reply("(the script has ended)"))
        for ev in (r(system, messages) if callable(r) else r):
            if ev["type"] == "hang":
                await anyio.sleep_forever()
            elif ev["type"] == "sleep":
                await anyio.sleep(ev["s"])
            else:
                yield ev


def user_texts(messages) -> list[str]:
    """The person's messages so far: the text of user messages that are not only tool results."""
    return ["".join(b["text"] for b in m["content"] if b["type"] == "text")
            for m in messages if m["role"] == "user" and any(b["type"] == "text" for b in m["content"])]


def _calls_answered(messages) -> int:
    """Tool-result messages since the person's last message."""
    k = 0
    for m in reversed(messages):
        if m["role"] == "user":
            if any(b["type"] == "text" for b in m["content"]):
                return k
            k += 1
    return k


def scripted(mode: str) -> FakeProvider:
    """ghz (default): a `run` of a 3-qubit GHZ state, then a line; echo: the message back;
    memory: "seen: " and every message the transcript holds (each without what was put in front
    of it); steps: three tool calls and a Markdown answer, a second apart; hang: waits until stopped;
    cells: a thought, then a recorded `run` and a `sweep` (cards the IDE inserts as cells), then a line;
    propose: a message that says "sweep" gets a proposal of a circuit cell and a sweep cell over
    it, to be run; "delete" one to delete the last cell; "edit" one to rewrite the first circuit; "bind"
    one a circuit with theta set to pi and a run cell over it; any other gets back the proposal
    reports it carries; search: a search run's rounds: round 1 adds qaoa and ma, evaluates both on
    dev and ma on held_out, keeps ma and discards qaoa; later rounds end at once; the report turn answers;
    probe: calls `ping`, as AI → Settings' Test asks."""
    def ghz(system, messages):
        if _calls_answered(messages) == 0:
            return reply("Building a GHZ state.", [("run", {"circuit": {"family": "ghz", "n": 3}, "observable": "Z0"})])
        return reply("The GHZ state gives ⟨Z0⟩ = 0 (exact).")

    def steps(system, messages):
        k = _calls_answered(messages)
        if k == 3:
            return [{"type": "sleep", "s": 1.0}] + reply("All **three** agree: $\\langle Z \\rangle = 1$.")
        name = ("run", "plan", "circuit_describe")[k]
        events = reply("Running the checks." if k == 0 else "", [(name, {"circuit": {"family": "ghz", "n": 3 + k}})])
        return ([{"type": "sleep", "s": 1.0}] if k else []) + events

    def cells(system, messages):
        if _calls_answered(messages) == 0:
            rx = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\nrx(theta) q[0];\n'
            thought = [{"type": "thinking", "text": "A run first, "}, {"type": "thinking", "text": "then a sweep of theta."}]
            return thought + reply("Running and sweeping.", [
                ("run", {"circuit": {"family": "ghz", "n": 2}, "observable": "Z0 Z1", "record": True}),
                ("sweep", {"circuit": rx, "observable": "Z0",
                           "axes": [{"param": "theta", "start": 0, "stop": 3.14159, "points": 9}]})])
        return reply("⟨Z0 Z1⟩ = 1 (exact); ⟨Z0⟩ follows cos θ.")

    def propose(system, messages):
        last = user_texts(messages)[-1]
        if _calls_answered(messages):  # quote what the tool said happens to it
            res = [b for b in messages[-1]["content"] if b["type"] == "tool_result"]
            status = re.search(r'"status": "([^"]*)"', res[-1]["content"] if res else "")
            return reply(f"Proposed: {status.group(1) if status else 'no status'}.")
        said = last.split("\n\n")[-1].splitlines()[-1]  # the message itself, after what went in front
        if not any(w in said for w in ("sweep", "delete", "edit", "bind")):
            return reply("Seen: " + " ".join(line for line in last.splitlines() if line.startswith("[Proposal ")))
        outline = next((t for t in reversed(user_texts(messages)) if "<notebook" in t), "")  # sent when it changed
        if "delete" in said:
            ids = re.findall(r"^\[\d+\] \S+ #(\S+)", outline, re.M)
            return reply("", [("notebook_propose", {"ops": [{"op": "delete", "id": ids[-1]}], "note": "Remove the last cell."})])
        rx = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\nrx(theta) q[0];\n'
        if "bind" in said:
            return reply("", [("notebook_propose", {"ops": [
                {"op": "insert", "id": "rx2", "kind": "circuit", "source": rx, "params": {"theta": 3.14159}},
                {"op": "insert", "id": "run2", "after": "rx2", "kind": "run", "circuit": "rx2", "observable": "Z0"}],
                "run": ["run2"], "note": "Z0 after rx(pi)."})])
        if "edit" in said:
            first = re.findall(r"^\[\d+\] circuit #(\S+)", outline, re.M)[0]
            return reply("", [("notebook_propose", {"ops": [{"op": "edit", "id": first, "source": rx}], "note": "A rotation instead."})])
        return reply("", [("notebook_propose", {"ops": [
            {"op": "insert", "id": "rx1", "kind": "circuit", "source": rx},
            {"op": "insert", "id": "sw1", "after": "rx1", "kind": "sweep", "circuit": "rx1", "observable": "Z0",
             "param": "theta", "start": 0, "stop": 3.14159, "points": 5}], "run": ["sw1"],
            "note": "Sweep theta on a one-qubit rotation."})])

    def search(system, messages):
        if "final report" in system:  # the run's report turn
            return reply("The scripted search kept ma (per-edge angles) over qaoa; nothing else was tried.")
        brief = user_texts(messages)[0]
        suite, p = re.search(r"suite '([^']+)', p = (\d+)", brief).groups()
        if int(re.search(r"This is round (\d+)", brief).group(1)) > 1:
            return reply("", [("round_done", {"note": "Nothing more to try."})])
        evals = {}  # (candidate, split) -> evaluation id, from the results so far
        for m in messages:
            for b in m["content"]:
                if b["type"] == "tool_result" and not b.get("is_error"):
                    try:
                        d = json.loads(b["content"])
                    except (ValueError, TypeError):
                        continue
                    if isinstance(d, dict) and isinstance(d.get("evaluation"), dict):
                        evals[d["candidate"], d["evaluation"]["split"]] = d["evaluation"]["id"]
        ev = lambda name, split: ("evaluate", {"candidate": name, "suite": suite, "p": int(p), "split": split})
        k = _calls_answered(messages)
        if k == 0:
            from ..recipe import QAOA

            ma = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
                  "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"},
                            {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}
            return reply("Two candidates: the baseline and per-edge angles.", [
                ("candidate_add", {"name": "qaoa", "recipe": QAOA, "rationale": "the baseline"}),
                ("candidate_add", {"name": "ma", "recipe": ma, "parent": "qaoa",
                                   "rationale": "a phase angle per edge may fit each graph better"})])
        if k == 1:
            return reply("", [ev("qaoa", "dev"), ev("ma", "dev")])
        if k == 2:
            return reply("", [ev("ma", "held_out")])
        if k == 3:
            if not all(key in evals for key in (("ma", "dev"), ("ma", "held_out"), ("qaoa", "dev"))):
                return reply("", [("round_done", {"note": "An evaluation failed; ending the round."})])
            return reply("", [
                ("candidate_decide", {"candidate": "ma", "verdict": "keep", "reason": "better on dev and held_out",
                                      "evidence": [evals["ma", "dev"], evals["ma", "held_out"]]}),
                ("candidate_decide", {"candidate": "qaoa", "verdict": "discard", "reason": "the baseline, beaten by ma",
                                      "evidence": [evals["qaoa", "dev"]]})])
        return reply("", [("round_done", {"note": "Kept ma; qaoa is the baseline."})])

    brains = {
        "ghz": ghz,
        "echo": lambda system, messages: reply(user_texts(messages)[-1]),
        "memory": lambda system, messages: reply(
            "seen: " + " | ".join(t.split("\n\n")[-1] for t in user_texts(messages))),
        "steps": steps,
        "hang": lambda system, messages: [{"type": "hang"}],
        "cells": cells,
        "propose": propose,
        "search": search,
        "probe": lambda system, messages: reply("", [("ping", {"ok": True})]),
    }
    if mode not in brains:
        raise ValueError(f"QTLESS_AI_FAKE: unknown mode {mode!r}; use one of {', '.join(brains)}")
    return FakeProvider(brain=brains[mode])
