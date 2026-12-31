"""Tutorial 10: the four ways into qtless, the parts behind them, and the one tool list."""
TITLE = "Four ways in, and what is behind them"
SUMMARY = "Python, the IDE, AI clients over MCP and the self-check; the nine parts in four layers; the 31 tools served three ways"

BELL = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[2];\nh q[0];\ncx q[0],q[1];'


def cells(c):
    c.md("""
        # Four ways in, and what is behind them

        So far every tutorial ran in this IDE. qtless has four doors, and three of them end in the same
        place: one function, `simulate`, and one store of runs at `~/.qtless`. A number is the same
        number whichever door you came through.
    """)
    c.diagram("ways-in", "The four ways in: the Python API, qtless-server with the IDE, qtless-mcp for AI clients, and qtless-doctor")
    c.md("""
        - **Python**: `import qtless as ql`, build a circuit, call `ql.simulate`. Pass `record=True` to
          keep the run in the store, where the IDE's Runs list shows it too.
        - **qtless-server**: this IDE, at `http://127.0.0.1:8000`. `--workspace <folder>` picks the
          folder the Explorer shows.
        - **qtless-mcp**: the same tools for an AI client such as Claude Code: over stdio, or over
          HTTP with `--http` (port 8770, path `/mcp`), which asks for a token.
        - **qtless-doctor**: a self-check of this machine: memory budget, limits, GPU against CPU.
          It runs nothing for you; it tells you what will fit.

        ## The same run, two ways

        In Python, the circuit below is three lines:

        ```python
        import qtless as ql

        c = ql.Circuit(2); c.h(0); c.cx(0, 1)
        r = ql.simulate(c, "Z0 Z1")
        print(r)                 # Result(method=stabilizer, <O>=1, exact, ...)
        print(r.plan.explain())  # which method, device, memory and why
        ```

        Here it is as a cell. Run it: the plan line names the same method, stabilizer, and the same
        answer, exactly 1, because the Run button calls the same `simulate`.
    """)
    c.circuit(BELL)
    c.run(observable="Z0 Z1")
    c.md("""
        ## The parts behind the doors

        Behind the doors, qtless is nine parts in four layers. The doors (server and IDE, tools and
        AI) take requests; the work layer knows circuits, the algorithm search, and optimisation;
        the running layer turns a circuit into a number; the store remembers.
    """)
    c.diagram("component-map", "The nine parts of qtless in four layers: doors, work, running and memory")
    c.md("""
        Three things there are one of: one front door to the engines (`simulate`, which asks the
        **planner** for a method and hands the work to the **runtime**), one tool list, and one GPU
        queue per program, so two runs never fight over the card.

        ## One tool list, served three ways

        Everything an AI model may do in qtless is one of **31 tools**: circuits, simulating,
        projects and problems, stored runs, and the algorithm search. The list is written once and
        served three ways.
    """)
    c.diagram("tool-registry", "The 31 tools in five groups, and the three ways they are served: qtless-mcp, the IDE chat and search runs")
    c.md("""
        - **qtless-mcp** serves all 31 to an outside AI client.
        - **The IDE chat** gets the 31 plus two of its own: reading the open notebook and proposing a
          change to it, which you accept or reject.
        - **A search run** gets only the 7 it needs, plus two to end a round and to finish.

        When a tool refuses, it says why and what to try: `[code] message`, then `Next:` with the fix.
        The model reads that line and usually corrects itself.

        **Try this:** change the observable to `Z0` and run again: the answer is exactly 0. Then, in
        the AI pane, ask *"plan a 40-qubit GHZ circuit"* and watch which tool the model calls.
    """)
