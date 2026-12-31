"""Seeds a store with one saved chat that shows every chat surface: tool steps with an
exact, a sampled and a failed card, a sweep and a shot run with stored data to plot, and a reply
with a table, code, math, a list and a quote. The page draws it from the store as it would a
reopened chat, so browser checks need no model.

  QTLESS_HOME=/tmp/demo .venv/bin/python bench/chat_demo_seed.py   # prints the chat id
"""
import asyncio
import json
import os
import time
import uuid

from qtless import tools as m
from qtless.store import Store

BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];\n'
RING = {"family": "qaoa_maxcut", "graph": "ring", "n": 4, "p": 1}
REPLY = "\n".join([
    "## Result",
    "For the Bell pair $\\langle Z_0 Z_1 \\rangle = 1$, and the sweep's minimum is below.",
    "",
    "| observable | value | exactness |",
    "|---|---|---|",
    "| $Z_0 Z_1$ | 1.0 | exact |",
    "| $X_0 X_1$ | 0.98 | sampled |",
    "",
    "$$",
    "S = \\langle A B \\rangle + \\langle A B' \\rangle + \\langle A' B \\rangle - \\langle A' B' \\rangle \\le 2\\sqrt 2",
    "$$",
    "",
    "```qasm",
    BELL.rstrip(),
    "ry(pi/4) q[1];  // rotate",
    "```",
    "",
    "```python",
    "def energy(theta: float) -> float:",
    '    """Expectation at theta."""',
    "    return -1.5 * cos(theta) + 0x1F  # a comment",
    "```",
    "",
    "1. Prepare the pair, see [CHSH](https://en.wikipedia.org/wiki/CHSH_inequality)",
    "   - one **Hadamard**, one *CNOT*",
    "",
    "> Exact values come from the state vector.",
])


async def tool_results():
    run = await m.run(BELL, observable="Z0 Z1", project="demo")
    shots = await m.run(BELL, shots=500, seed=7, project="demo")
    sweep = await m.sweep(RING, observable="Z0 Z1 + Z1 Z2 + Z2 Z3 + Z3 Z0",
                          axes=[{"param": "gamma", "start": 0, "stop": 1.5, "points": 12},
                                {"param": "beta", "start": 0, "stop": 1.5, "points": 12}], project="demo")
    return run, shots, sweep


def main():
    home = os.environ["QTLESS_HOME"]
    s = Store(home)
    if "demo" not in {p["name"] for p in s.projects()}:
        s.create_project("demo", "Show every chat surface")
    s.close()
    run, shots, sweep = asyncio.run(tool_results())
    calls = [("run", {"circuit": BELL, "observable": "Z0 Z1"}, run, False),
             ("run", {"circuit": BELL, "shots": 500}, shots, False),
             ("sweep", {"circuit": RING, "axes": "gamma, beta"}, sweep, False),
             ("plan", {"circuit": {"family": "ghz", "n": 90}}, "[too_large] 90 qubits do not fit\nNext: try method=mps", True)]
    s = Store(home)
    try:
        cid = uuid.uuid4().hex
        s.create_chat(cid, "demo", "Every chat surface", "sonnet")
        t = s.start_turn(cid, "Check a Bell pair, sample it, and sweep QAOA on a 4-ring.")
        s.add_chat_event(cid, t, {"type": "text", "text": "Running the checks."})
        at = time.time() - 60
        for k, (name, args, result, error) in enumerate(calls):
            s.add_chat_event(cid, t, {"type": "tool_call", "id": f"c{k}", "name": name, "input": args, "at": at})
            at += 1.5 + k
            text = result if isinstance(result, str) else json.dumps(result, default=float)
            s.add_chat_event(cid, t, {"type": "tool_result", "id": f"c{k}", "text": text, "error": error, "at": at})
        s.add_chat_event(cid, t, {"type": "text", "text": REPLY})
        s.add_chat_event(cid, t, {"type": "done", "seconds": 4.2, "cost_usd": 0.012, "stopped": False})
    finally:
        s.close()
    print(cid)


if __name__ == "__main__":
    main()
