"""Tutorial 1: a first run, from the screen to a labelled number."""
TITLE = "A first run"
SUMMARY = "What qtless is, the IDE screen, and one Bell circuit run from a click to a labelled number"

BELL = """
    OPENQASM 2.0;
    include "qelib1.inc";
    qreg q[2];
    h q[0];
    cx q[0], q[1];
"""


def cells(c):
    c.md("""
        # A first run

        A quantum computer runs **programs made of gates on qubits**. Real ones are rare, small and
        noisy, so people test and study their programs on an ordinary computer that works out what
        the quantum one would output. qtless is that simulator: give it a program and a question,
        and it picks the fastest way to compute the answer that fits this machine, then tells you
        **how far to trust the number**.
    """)
    c.diagram("system-map", "The system on one page: who uses qtless, the planner, the methods, the labelled answer, search and the store")
    c.md("""
        ## The screen

        This page is a **notebook**: a list of cells you run from top to bottom. There are four kinds:

        - **markdown** cells, like this one: notes, with formulas such as $\\langle Z_0 Z_1 \\rangle$;
        - **circuit** cells: the program in OpenQASM, drawn beside it as you type;
        - **run** cells: a question about the circuit cell above them, and its answer;
        - **sweep** cells: the same question asked across a range of one knob, as a curve.

        Select a cell and press **Shift+Enter** to run it and move on, or **Run all** in the toolbar.
        The rail at the far left switches the side pane between the **Explorer** (files, projects,
        recorded runs, examples) and these **Tutorials**; the AI pane on the right is a chat that
        can read and change this notebook.
    """)
    c.diagram("ide-tour", "A tour of the IDE: each part of the screen and the server route behind it")
    c.md("""
        ## Your first program

        Two qubits: an **H** gate on qubit 0 turns it into a fair coin, then a **CNOT** (`cx`)
        copies it onto qubit 1. The drawing beside the code shows the same two steps.
    """)
    c.circuit(BELL)
    c.md("""
        ## Ask it something

        The run cell below asks two things of the circuit above it:

        - the **average of Z0·Z1**: +1 for every reading where the two bits agree, −1 where they differ;
        - **1000 shots**: read both bits 1000 times and count the patterns.

        Run it (Shift+Enter). You should see `1` with the label **exact**, the method that computed
        it, the time, and a histogram of the 1000 readings under *Histogram*.
    """)
    c.run(observable="Z0 Z1", shots=1000)
    c.md("""
        ## What just happened

        Your click went to the server, which checked the circuit, waited its turn for the GPU,
        **planned** (every gate here is a "Clifford" gate, so the fast *stabilizer* method is exact),
        simulated, **labelled** the answer and **recorded** it: it is now under *Explorer → Runs*.
    """)
    c.diagram("life-of-a-run", "The life of one run: check, GPU queue, plan, simulate, label, record, back to the screen")
    c.md("""
        ## Try this

        1. Add a line `x q[1];` at the end of the circuit and run again: the bits now always
           *differ*, so the average becomes −1 and the counts show only `01` and `10`.
        2. Set shots to 10: the counts get lumpy, but the average stays exact. Shots are samples;
           the average is computed.
        3. Ask the AI pane: *"Explain this circuit"*.

        **Next:** *Qubits and gates* explains what H and CNOT actually do to the two numbers a
        qubit holds.
    """)
