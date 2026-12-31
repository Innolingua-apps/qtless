"""The search runner:
a search run's rounds through the agent loop, with the search tools only, inside its caps.

Internal: not part of the public surface (see qtless/__init__.py); it may change between versions.
"""
from __future__ import annotations

import copy
import dataclasses
import json
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import anyio

from . import evaluate, search, tools
from .ai.config import ConfigError, load_config
from .ai.loop import AgentLoop, Stop
from .ai.providers import ProviderError, Settings, for_model
from .ai.spend import day_starts, over_cap, price
from .errors import format_error
from .store import Store, default_home
from .tools import ToolResult, ToolSpec

log = logging.getLogger(__name__)

ALLOWED = ("recipe_help", "recipe_validate", "candidate_add", "evaluate", "leaderboard", "candidate_decide",
           "project_note")
MAX_ROUND_CALLS = 40
REPORT_TOKENS = 4000  # the final report is one short reply
MIN_TOKENS = 256  # the smallest output a call may still ask for, near the dollar cap

_ROUND_TOOLS = (
    ToolSpec("round_done", "End this round with a note of what was tried and learned; the next round starts "
             "fresh from the run brief and this note.", None,
             {"type": "object", "properties": {"note": {"type": "string", "description": "What was tried, "
              "what was learned, what to try next."}}, "required": ["note"]}),
    ToolSpec("search_finish", "End the whole run with its final report: what was tried, what was kept, what to "
             "try next. Use it when the goal is met or nothing promising is left.", None,
             {"type": "object", "properties": {"report": {"type": "string"}}, "required": ["report"]}),
)


def _refuse(code: str, message: str, nxt: str) -> ToolResult:
    return ToolResult(False, error=format_error(code, message, nxt))


def _without_author(params: dict) -> dict:
    out = copy.deepcopy(params)
    out.get("properties", {}).pop("author", None)
    if "required" in out:
        out["required"] = [r for r in out["required"] if r != "author"]
    return out


class SearchTools:
    """The tools of a search run's round, over `tools.registry`: the allowlist, the run's project and
    setting, author `ai`, plus round_done and search_finish. `state` collects the round's "calls",
    "keeps" (successful keep decisions) and "end" (("done", note) or ("finish", report)). Candidates
    and decisions are tagged through `tools.search_run`, which the runner sets."""

    def __init__(self, run: dict, state: dict, registry=None):
        self.run, self.state, self.registry = run, state, registry or tools.registry

    def specs(self) -> list[ToolSpec]:
        out = []
        for name in ALLOWED:
            t = self.registry.get(name)
            out.append(ToolSpec(t.name, t.description, t.fn, _without_author(t.parameters)))
        return out + list(_ROUND_TOOLS)

    async def call(self, name: str, arguments: dict, progress=None) -> ToolResult:
        st = self.state
        st["calls"] = st.get("calls", 0) + 1
        if st["calls"] > MAX_ROUND_CALLS:
            return _refuse("limit", f"a round makes at most {MAX_ROUND_CALLS} tool calls; this one was not run",
                           "nothing; the round ends now")
        if name in ("round_done", "search_finish") and "end" in st:  # other calls of the same message still run
            return _refuse("round_over", "this round has ended", "nothing; the next round starts on its own")
        if name in ("round_done", "search_finish"):
            key = "note" if name == "round_done" else "report"
            text = arguments.get(key)
            if not isinstance(text, str) or not text.strip():
                return _refuse("invalid_request", f"{name} needs a {key}", f"call {name} with a {key}")
            st["end"] = ("done" if name == "round_done" else "finish", text.strip())
            return ToolResult(True, data="The round is over." if name == "round_done" else "The run is over.")
        if name not in ALLOWED:
            return _refuse("not_allowed", f"{name} is not a tool of a search run", f"use one of {', '.join(ALLOWED)}, "
                           "round_done or search_finish")
        args = dict(arguments)
        project = self.run["project"]
        if "project" in self.registry.get(name).parameters.get("properties", {}) or name == "project_note":
            key = "name" if name == "project_note" else "project"
            if args.get(key, project) != project:
                return _refuse("not_allowed", f"this run works in project {project!r} only",
                               f"leave out {key}, or pass {project!r}")
            args[key] = project
        if name in ("candidate_add", "candidate_decide", "project_note"):
            args["author"] = "ai"
        if name == "evaluate":
            args.setdefault("suite", self.run["suite"])
            args.setdefault("p", self.run["p"])
            why = self._outside(args)
            if why:
                return _refuse("outside_setting", why, f"evaluate on suite {self.run['suite']!r} at "
                               f"p={self.run['p']}, either split, without a protocol")
        r = await self.registry.call(name, args, progress=progress)
        if name == "candidate_decide" and r.ok and args.get("verdict") == "keep":
            st["keeps"] = st.get("keeps", 0) + 1
        return r

    def _outside(self, args: dict) -> str | None:
        run = self.run
        if args.get("suite") != run["suite"] or args.get("p") != run["p"]:
            return (f"this run evaluates on suite {run['suite']!r} at p={run['p']}, not "
                    f"{args.get('suite')!r} at p={args.get('p')!r}")
        if args.get("protocol") is not None:
            return "this run evaluates with the protocol it started with; leave protocol out"
        if evaluate.protocol_id(None) != run["protocol_id"]:
            return ("the default evaluation protocol changed since this run started, so its evaluations would not "
                    "compare; end the round and the run (search_finish)")
        return None


# -- the runner ----------------------------------------------------------------------------------
SYSTEM = """You run an autonomous search for MaxCut circuit recipes toward the goal the run brief states, in \
rounds, with no person watching. Each round starts fresh from the run brief (the user message), \
which holds everything earlier rounds left: the ranked tables, every decision with its suggested verdict, and \
the round notes.

A round: propose 1 to 3 variants (recipe_help gives the recipe grammar; recipe_validate a recipe before \
candidate_add, naming its parent and why it might do better), evaluate them on dev, confirm promising ones on \
held_out, then candidate_decide each one you can decide, citing the evaluation ids. End the round with \
round_done(note): what was tried, what was learned, what to try next. Meeting the goal does not end the \
search: keep improving on the best kept recipe (a higher mean ratio, or about the same ratio with fewer \
parameters) while you can name such a next step in the setting (the run's suite, p and protocol). End the whole \
run with search_finish(report) only when nothing promising is left in the setting or less than a tenth of a cap \
is left (the brief's "Caps left" line is the budget, not a reason to stop early). When you finish, say why in \
the report.

Rules: compare like with like (the run's suite, p and protocol only; evaluate refuses anything else); confirm \
on held_out before keeping; a decision against the suggested verdict needs its reason. A round ends after \
{max_calls} tool calls. Tool errors read "[code] message" then "Next:" with what to do."""

REPORT_SYSTEM = """A search for MaxCut circuit recipes has ended. Write its final report for the person who \
launched it, in a few short paragraphs: what was tried, what was kept and on what evidence, what to try next. \
Use only what the brief says."""


def _when(iso: str) -> float:
    return datetime.fromisoformat(iso).timestamp()


def _unwrap(e: BaseException) -> BaseException:
    while len(getattr(e, "exceptions", ())) == 1:  # a task group's wrapping
        e = e.exceptions[0]
    return e


class Runner:
    """Runs a `running` search run's remaining rounds (`run()`), then ends it: finished, stopped or
    failed, always with a report. A run left running (the process died) resumes at its next round."""

    def __init__(self, run_id: str, home=None, provider=None, cfg=None, clock=time.time, poll: float = 0.5):
        self.run_id, self.home, self.provider, self.cfg = run_id, home, provider, cfg
        self._reload = cfg is None  # caps are re-read from ai.toml at each check, as the chat does
        self.clock, self.poll = clock, poll
        self.prefix = f"search-{run_id}-"

    # -- the run ---------------------------------------------------------------------------
    def run(self) -> dict:
        with Store(self.home) as s:
            run = s.search_run(self.run_id)
            if run["status"] != "running":
                raise ValueError(f"search run {self.run_id} is {run['status']}; only a running run is run "
                                 "(claim_search_run starts one)")
            try:
                self._setup(run)
            except (ProviderError, ConfigError) as e:
                return self._end(s, "failed", str(e).split("\n")[0], "failed")
            if price(self.model, {"input_tokens": 1}, self.cfg.prices) is None:
                return self._end(s, "failed", f"[price] no known price for {self.model}, so the run's dollar cap "
                                 "cannot hold; add it under [prices] in ai.toml", "failed")
            notes = [n for n in run["notes"] if isinstance(n, dict)]
            if notes:  # a resume: the round count, and the checks the last round may not have reached
                if run["rounds"] < notes[-1]["round"]:
                    s.update_search_run(self.run_id, rounds=notes[-1]["round"])
                after = self._after_round(s, run, {"finish": notes[-1].get("finish")})
                if after:
                    return self._end(s, *after)
            while True:
                stop = self._stop_reason(s, run)
                if stop:
                    return self._end(s, "stopped", *stop)
                k = s.search_run(self.run_id)["rounds"] + 1
                end = self._round(s, run, k)
                after = self._after_round(s, run, end)
                if after:
                    return self._end(s, *after)

    def fail(self, reason: str) -> dict:
        """End a run that is still running as failed, with the plain report (no report turn):
        what the worker does when run() raised."""
        with Store(self.home) as s:
            if s.search_run(self.run_id)["status"] != "running":
                return s.search_run(self.run_id)
            return self._end(s, "failed", reason, "failed")

    def _setup(self, run):
        injected = self.provider is not None  # a test's provider; ai.toml's own must have passed Test
        fake = os.environ.get("QTLESS_AI_FAKE")
        if self.provider is None and fake:  # the browser checks, as the chat does
            from .ai.fake import scripted

            if fake != "search":
                log.warning("QTLESS_AI_FAKE=%s drives this search run; only the 'search' mode is a search brain", fake)

            self.provider = scripted(fake)
        self.cfg = self.cfg or load_config()
        try:
            entry, self.model = self.cfg.model_for(run["model"])
        except ConfigError:
            if self.provider is None:
                raise
            entry, self.model = None, run["model"].rpartition(":")[2]
        if entry is not None and not injected:  # qtless-mcp queues without this check: it has no key to fingerprint
            from .ai.verified import is_verified

            if not is_verified(entry):
                raise ProviderError(f"[not_set_up] provider {entry.name} has not passed Test with its current "
                                    "settings and key: open AI → Settings and press Test")
        self.settings = Settings(model=self.model, effort=run["effort"])
        self.out_price = price(self.model, {"output_tokens": 1_000_000}, self.cfg.prices)
        self.provider = self.provider or for_model(run["model"], self.cfg)

    def _caps(self):
        """The config with the daily and monthly caps as ai.toml holds them now (a lowered cap holds mid-run)."""
        if self._reload:
            try:
                fresh = load_config()
                self.cfg = dataclasses.replace(self.cfg, daily=fresh.daily, monthly=fresh.monthly)
            except ConfigError:
                pass  # keep the caps the run started with
        return self.cfg

    def _spend(self, s) -> float:
        return s.chat_spend(self.prefix)

    def _stop_reason(self, s, run) -> tuple[str, str] | None:
        """(reason, kind) when the run must stop before its next model call."""
        now = s.search_run(self.run_id)
        spent = self._spend(s)
        if spent >= run["max_dollars"]:
            return f"dollar cap: ${spent:.2f} of ${run['max_dollars']:.2f} spent", "dollars"
        hours = (self.clock() - _when(now["started_at"])) / 3600
        if hours >= run["max_hours"]:
            return f"time cap: {run['max_hours']:g} h", "time"
        if now["stop_requested"]:
            return "stop requested", "stop"
        t = s.spend_totals(*day_starts())
        over = over_cap(t["today"], t["month"], self._caps())
        if over:
            return over.split("\n")[0], "budget"
        return None

    def _after_round(self, s, run, end) -> tuple[str, str, str] | tuple[str, str, str, str] | None:
        if end.get("finish") is not None:
            return "finished", "the agent finished the run", "finish", end["finish"]
        now = s.search_run(self.run_id)
        notes = [n for n in now["notes"] if isinstance(n, dict)]
        if len(notes) >= 2 and notes[-1]["failed"] and notes[-2]["failed"]:
            return "failed", f"two failed rounds in a row; the last: {notes[-1]['failed']}", "failed"
        stop = self._stop_reason(s, run)
        if stop:
            return ("stopped", *stop)
        if now["rounds"] >= run["max_rounds"]:
            return "stopped", f"round cap: {run['max_rounds']} rounds", "rounds"
        n = run["stall_rounds"]
        if len(notes) >= n and not any(x["keeps"] for x in notes[-n:]):
            return "stopped", f"stall: {n} rounds in a row without a new keep", "stall"
        return None

    def _end(self, s, status, reason, kind, report=None) -> dict:
        s.update_search_run(self.run_id, status=status, stop_reason=reason,
                            report=report or self._plain_report(s, reason), spend=self._spend(s))
        if report is None and kind not in ("dollars", "budget", "failed"):
            text = self._report_turn(s, reason)
            if text:
                s.update_search_run(self.run_id, report=text)
        s.update_search_run(self.run_id, spend=self._spend(s))
        return s.search_run(self.run_id)

    def _plain_report(self, s, reason) -> str:
        run = s.search_run(self.run_id)
        lines = [f"The run ended: {reason}.", f"Rounds: {run['rounds']}; spent ${self._spend(s):.4f}."]
        for n in run["notes"]:
            if isinstance(n, dict):
                lines.append(f"Round {n['round']}: {n['note']}" + (f" (failed: {n['failed']})" if n["failed"] else ""))
        kept = [c["name"] for c in self._candidates(s, run) if c["status"] == "keep"]
        lines.append("Kept: " + (", ".join(kept) if kept else "nothing") + ".")
        return "\n".join(lines)

    @staticmethod
    def _candidates(s, run) -> list[dict]:
        try:
            return search.candidates(s, run["project"])
        except search.SearchError:
            return []

    # -- a round ----------------------------------------------------------------------------
    def _round(self, s, run, k: int) -> dict:
        """Round k as one fresh conversation; writes its note and the run's rounds and spend.
        Returns {"finish": report or None}."""
        state: dict = {}
        why: dict = {}  # how before_call ended the round

        def before_call():
            if "end" in state:
                why["kind"] = "end"
                return "[round_over] the round has ended"
            if state.get("calls", 0) >= MAX_ROUND_CALLS:
                why["kind"] = "limit"
                return f"[limit] this round made {MAX_ROUND_CALLS} tool calls"
            stop = self._stop_reason(s, run)
            if stop:
                why["kind"] = "stop"
                return f"[stopped] {stop[0]}"
            return None

        chat_id = f"{self.prefix}{k}-{uuid.uuid4().hex[:4]}"
        system = SYSTEM.format(max_calls=MAX_ROUND_CALLS)
        out = self._converse(s, run, chat_id, f"Search {self.run_id}, round {k}", system, self._brief(s, run, k),
                             SearchTools(run, state), before_call)
        end = state.get("end")
        failed = None
        if end:
            note = end[1]
        elif why.get("kind") == "limit" or any(e.startswith("[limit]") for e in out["errors"]):
            note = f"The round ended after {MAX_ROUND_CALLS} tool calls. " + (out["texts"][-1] if out["texts"] else "")
        elif why.get("kind") == "stop":
            note = f"The round was stopped ({out['stopped']}). " + (out["texts"][-1] if out["texts"] else "")
        elif out["errors"]:
            failed = out["errors"][-1].split("\n")[0]
            note = f"The round failed: {failed}"
        else:
            note = out["texts"][-1] if out["texts"] else "(the round ended without a note)"
        s.add_round_note(self.run_id, {"round": k, "note": note.strip(), "keeps": state.get("keeps", 0),
                                       "calls": state.get("calls", 0), "usd": round(s.chat_spend(chat_id), 6),
                                       "failed": failed, "finish": end[1] if end and end[0] == "finish" else None})
        s.update_search_run(self.run_id, rounds=k, spend=self._spend(s))
        return {"finish": end[1] if end and end[0] == "finish" else None}

    def _report_turn(self, s, reason) -> str | None:
        """One short tool-less turn that writes the final report; None if it fails."""
        run = s.search_run(self.run_id)

        def before_call():
            t = s.spend_totals(*day_starts())
            return over_cap(t["today"], t["month"], self._caps())

        brief = self._brief(s, run, None) + (f"\n\nThe run has ended: {reason}. Write its final report: what was "
                                             "tried, what was kept, what to try next.")
        out = self._converse(s, run, f"{self.prefix}report-{uuid.uuid4().hex[:4]}", f"Search {self.run_id}, report",
                             REPORT_SYSTEM, brief, _NoTools(), before_call, max_calls=1, max_tokens=REPORT_TOKENS)
        text = "\n\n".join(t for t in out["texts"] if t.strip())
        return None if out["errors"] or not text.strip() else text.strip()

    def _converse(self, s, run, chat_id, title, system, brief, toolset, before_call, max_calls=None,
                  max_tokens=None) -> dict:
        """One conversation through the agent loop, its transcript and spend written as it goes.
        Returns {"errors", "texts", "stopped"}: the loop's error events (before_call's own included),
        the assistant's texts."""
        s.create_chat(chat_id, run["project"], title, run["model"])
        turn = s.start_turn(chat_id, brief)
        first = {"role": "user", "content": [{"type": "text", "text": brief}]}
        s.add_chat_message(chat_id, turn, "user", first["content"])
        out = {"errors": [], "texts": [], "stopped": None}
        model, provider = self.model, self.provider

        def emit(ev):
            kind = ev["type"]
            if kind == "usage":
                s.add_spend(chat_id, turn, provider.name, model, ev, price(model, ev, self.cfg.prices))
            elif kind == "error":
                out["errors"].append(ev["message"])
            elif kind == "text":
                out["texts"].append(ev["text"])

        def append(m):
            s.add_chat_message(chat_id, turn, m["role"], m["content"], model if m["role"] == "assistant" else None)

        base = dataclasses.replace(self.settings, max_tokens=max_tokens) if max_tokens else self.settings

        def guarded():
            msg = before_call()
            if msg and msg.startswith("[stopped] "):
                out["stopped"] = msg[len("[stopped] "):]
            if not msg and self.out_price:  # a call's output may not cost more than the dollars left
                left = max(0.0, run["max_dollars"] - self._spend(s))
                fit = int(left / self.out_price * 1_000_000)
                loop.settings = dataclasses.replace(base, max_tokens=max(MIN_TOKENS, min(base.max_tokens, fit)))
            return msg

        loop = AgentLoop(provider, toolset, base, system, before_call=guarded,
                         max_calls=max_calls or MAX_ROUND_CALLS + 5)
        stop = Stop()
        watcher = _Watcher(self, run, stop)
        token = tools.search_run.set(self.run_id)
        watcher.start()
        try:
            anyio.run(loop.run, [first], emit, append, stop)
        except Exception as e:  # noqa: BLE001 - a provider or loop failure fails the round, not the runner
            e = _unwrap(e)
            out["errors"].append(f"[internal_error] {type(e).__name__}: {e}")
        finally:
            watcher.stop()
            tools.search_run.reset(token)
        if out["stopped"] or any(e.startswith(("[round_over]", "[limit]")) for e in out["errors"][-1:]):
            out["errors"] = [e for e in out["errors"] if not e.startswith(("[round_over]", "[limit]", "[stopped]"))]
        return out

    # -- the brief ---------------------------------------------------------------------------
    def _brief(self, s, run, k: int | None) -> str:
        now = s.search_run(self.run_id)
        spent = self._spend(s)
        hours = (self.clock() - _when(now["started_at"])) / 3600
        lines = [f"Goal: {run['goal']}",
                 f"Project: {run['project']}. Setting: suite {run['suite']!r}, p = {run['p']}, the default protocol "
                 f"({run['protocol_id'][:12]}). Evaluate only in this setting (split dev or held_out)."]
        if k is not None:
            lines.append(f"This is round {k} of at most {run['max_rounds']}. Caps left: "
                         f"${max(0.0, run['max_dollars'] - spent):.2f} of ${run['max_dollars']:.2f}, "
                         f"{max(0.0, run['max_hours'] - hours):.2f} h of {run['max_hours']:g} h. "
                         f"The run stops after {run['stall_rounds']} rounds in a row without a new keep.")
        for split in ("dev", "held_out"):
            try:
                rows = search.leaderboard(s, run["project"], run["suite"], run["p"], split,
                                          protocol_id=run["protocol_id"])["rows"]
            except (search.SearchError, KeyError, ValueError):
                rows = []
            lines.append(f"\nRanked table, {split}:" + ("" if rows else " (nothing evaluated yet)"))
            for r in rows:
                vs = r.get("vs_reference") or {}
                d = f", vs reference d = {vs['mean_d']:+.4f} ± {vs['se']:.4f}" if "mean_d" in vs and "se" in vs else ""
                lines.append(f"- {r['name']}: mean ratio {r['mean_ratio']:.4f}, worst {r['worst_ratio']:.4f}{d}, "
                             f"{r['status']}{', not distinguishable from the row above' if r.get('not_distinguishable') else ''}"
                             f" (evaluation {r['evaluation']})")
        cands = self._candidates(s, run)
        lines.append("\nCandidates (recipe as canonical JSON):" + ("" if cands else " none yet"))
        for c in cands:
            recipe = json.dumps(c["canonical"], separators=(",", ":"))
            lines.append(f"- {c['name']} (parent {c['parent'] or 'none'}, {c['status']}, by {c['author']}): "
                         f"{c['rationale']}\n  {recipe}")
        decided = [(c, d) for c in cands for d in c["decisions"]]
        lines.append("\nDecisions so far:" + ("" if decided else " none"))
        for c, d in decided:
            sug = d["suggested"].get("verdict") if isinstance(d["suggested"], dict) else d["suggested"]
            lines.append(f"- {c['name']}: {d['verdict']} by {d['author']} ({d['reason']}); suggested: {sug}")
        notes = [n for n in now["notes"] if isinstance(n, dict)]
        lines.append("\nRound notes:" + ("" if notes else " none yet (this is the first round)"))
        for n in notes:
            lines.append(f"- Round {n['round']}: {n['note']}")
        return "\n".join(lines)


class _NoTools:
    def specs(self):
        return []

    async def call(self, name, arguments, progress=None):
        return ToolResult(False, error=format_error("not_allowed", "no tools in the report turn", "answer with the report as text"))


class _Watcher:
    """While a round runs: on a stop request or past the time cap, cancel the running evaluation
    job (it is stored `stopped` and resumes later). It keeps cancelling while the stop stands, since
    a job clears a cancel asked for before it started."""

    def __init__(self, runner, run, stop):
        self.runner, self.run, self.job = runner, run, stop.job
        self.done = threading.Event()
        self.thread = threading.Thread(target=self._watch, daemon=True, name=f"search-{run['id'][:8]}")

    def start(self):
        self.thread.start()

    def stop(self):
        self.done.set()
        self.thread.join()

    def _watch(self):
        with Store(self.runner.home) as s:
            limit = _when(s.search_run(self.run["id"])["started_at"]) + self.run["max_hours"] * 3600
            while not self.done.wait(self.runner.poll):
                if self.job.running and (self.runner.clock() >= limit
                                         or s.search_run(self.run["id"])["stop_requested"]):
                    self.job.cancel.set()


class Worker:
    """Runs search runs in this process (qtless-server), one at a time since they share the GPU:
    first a run left `running` (the process stopped during it; it resumes at its next round),
    then the oldest `queued` one. It is the only runner of a run: the runner takes no lease."""

    def __init__(self, home=None, runner=None, poll: float = 2.0):
        self.home, self.poll = home, poll
        self.runner = runner or (lambda run_id: Runner(run_id, home=home))

    def step(self) -> str | None:
        """Run one run to its end; its id, or None when there was none to run."""
        if not (Path(self.home) if self.home is not None else default_home()).joinpath("store.sqlite").exists():
            return None  # nothing was ever stored: do not create the home just to look
        with Store(self.home) as s:
            left = [r for r in s.search_runs() if r["status"] == "running"]
            run = min(left, key=lambda r: r["started_at"] or "") if left else s.claim_search_run()
        if run is None:
            return None
        try:
            self.runner(run["id"]).run()
            with Store(self.home) as s:
                left_running = s.search_run(run["id"])["status"] == "running"
            if left_running:  # no path does this today; a run left running would block the queue
                self._fail(run["id"], "[internal_error] the runner returned with the run still running")
        except Exception as e:  # noqa: BLE001 - one run's failure ends that run, not the worker
            log.exception("search run %s", run["id"])
            self._fail(run["id"], f"[internal_error] {type(e).__name__}: {e}")
        return run["id"]

    def _fail(self, run_id: str, reason: str):
        """End the run as failed, with its plain report if that can be built: a run left running
        would be resumed first on every step, and no other run would start."""
        try:
            self.runner(run_id).fail(reason)
            return
        except Exception:  # noqa: BLE001
            log.exception("search run %s: the failed run's report", run_id)
        with Store(self.home) as s:
            if s.search_run(run_id)["status"] == "running":
                s.update_search_run(run_id, status="failed", stop_reason=reason, report=f"The run ended: {reason}.")

    def serve(self, stop: threading.Event):
        """Run runs until `stop` is set, looking for new ones every `poll` seconds when idle."""
        while not stop.is_set():
            try:
                ran = self.step()
            except Exception:  # noqa: BLE001 - e.g. a store error between runs: try again later
                log.exception("search worker")
                ran = None
            if ran is None:
                stop.wait(self.poll)
