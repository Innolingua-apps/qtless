"""Seeds a store with one saved chat that shows the search views: an evaluate card (with
its ratio-against-size plot behind "Show data") and the leaderboard table. Real evaluations on a
small suite, so the cards carry the tools' own result shapes.

  QTLESS_HOME=/tmp/s .venv/bin/python bench/chat_search_seed.py   # prints the chat id
"""
import json
import os
import time
import uuid

import anyio

from qtless.mcp_server import server as mcp
from qtless.recipe import QAOA
from qtless.store import Store

SPEC = {"suite": 1, "name": "tiny", "graphs": {"kind": "ring", "n": [4, 5, 6, 7]}, "held_out": 0.25}
FAST = {"restarts": 0, "max_iter": 20}
MA = {"recipe": 1, "init": [{"gate": "h", "on": "nodes"}],
      "layer": [{"gate": "rzz", "on": "edges", "angle": "2*w*gamma{l}_{e}"},
                {"gate": "rx", "on": "nodes", "angle": "2*beta{l}"}]}


def call(name, args):
    out = anyio.run(mcp.call_tool, name, args)
    return out.structured_content if out.structured_content is not None else json.loads(out.content[0].text)


def main():
    home = os.environ["QTLESS_HOME"]
    call("project_create", {"name": "search", "goal": "beat QAOA on rings"})
    call("candidate_add", {"project": "search", "name": "qaoa", "recipe": QAOA, "rationale": "baseline",
                           "author": "human"})
    call("candidate_add", {"project": "search", "name": "ma", "recipe": MA, "parent": "qaoa",
                           "rationale": "an angle per edge"})
    call("suite_create", {"spec": SPEC})
    base = {"project": "search", "suite": "tiny", "p": 1, "protocol": FAST, "device": "cpu"}
    ev = call("evaluate", {**base, "candidate": "ma"})
    call("evaluate", {**base, "candidate": "qaoa"})
    lb_args = {"project": "search", "suite": "tiny", "p": 1, "protocol": FAST}
    lb = call("leaderboard", lb_args)
    calls = [("evaluate", {**base, "candidate": "ma"}, ev), ("leaderboard", lb_args, lb)]
    s = Store(home)
    try:
        cid = uuid.uuid4().hex
        s.create_chat(cid, "search", "Search views", "sonnet")
        t = s.start_turn(cid, "Score the per-edge candidate and rank everything.")
        at = time.time() - 30
        for k, (name, args, result) in enumerate(calls):
            s.add_chat_event(cid, t, {"type": "tool_call", "id": f"c{k}", "name": name, "input": args, "at": at})
            at += 3
            s.add_chat_event(cid, t, {"type": "tool_result", "id": f"c{k}", "text": json.dumps(result, default=float),
                                      "error": False, "at": at})
        s.add_chat_event(cid, t, {"type": "text", "text": "The per-edge candidate ties the reference."})
        s.add_chat_event(cid, t, {"type": "done", "seconds": 4.2, "cost_usd": 0.01, "stopped": False})
    finally:
        s.close()
    print(cid)


if __name__ == "__main__":
    main()
