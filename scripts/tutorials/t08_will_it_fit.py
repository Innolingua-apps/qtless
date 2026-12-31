"""Tutorial 8: what a circuit is, how the planner chooses a method, and the memory budget."""
TITLE = "Will it fit? Circuits and the planner"
SUMMARY = "What a circuit holds, how the planner picks a method before anything runs, and how much memory it may use"

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'


def chain(n, layers):
    """RY on every qubit, then CNOTs down the line, repeated."""
    return HEAD + f"qreg q[{n}];\n" + ("ry(t) q;\n" + "".join(f"cx q[{i}], q[{i + 1}];\n" for i in range(n - 1))) * layers


def dense(n, layers):
    """RY on every qubit, then CZ between every pair a few apart: entangles fast."""
    out = HEAD + f"qreg q[{n}];\n"
    for layer in range(layers):
        out += "ry(t) q;\n" + "".join(f"cz q[{i}], q[{(i + 1 + layer) % n}];\n" for i in range(n))
    return out


def cells(c):
    c.md("""
        # Will it fit? Circuits and the planner

        Before anything runs, qtless makes a **plan**: which method, on which device, using how much
        memory, and why. This tutorial looks at what goes in (a circuit and a question) and how the
        planner decides.

        ## What a circuit holds

        A qubit count and a list of steps, run in order. No loops, no branches, no measurement: the
        question (the observable) and the knob values come with each run. An angle may be a knob,
        as `scale × name + offset`.
    """)
    c.diagram("circuit-model", "The circuit model: a qubit count, a list of steps, knobs as names, the question beside it")
    c.diagram("circuit-ins-and-outs", "Ways in and ways out: Python, OpenQASM, Qiskit, JSON, files, families, recipes, IDE examples")
    c.md("""
        The notebook speaks OpenQASM 2. Other ways in (Python, Qiskit, JSON, named families) all
        become the same list of steps.

        ## How the planner chooses

        Noise decides first. Without noise, the planner tries the **cheapest exact method first** and
        falls back to approximations only when nothing exact fits. The plan line under a run cell
        names the method, the memory it needs on which device, and the reason.
    """)
    c.diagram("engine-selection", "Engine selection: the questions the planner asks, in order, and where each answer leads")
    c.md("""
        A 22-qubit circuit that entangles everything: no Clifford shortcut, no small light cone. It
        fits in memory, so the state vector answers exactly. Read the plan line under the result: the
        memory it needed, out of how much, and why it chose that method.
    """)
    c.circuit(dense(22, 4), t=0.5)
    c.run(observable="Z0 Z11")
    c.md("""
        ## The memory budget

        A state vector doubles with every qubit. Before every run the planner asks how much memory it
        may use (what the machine has free, minus a reserve) and works out the largest circuit that fits.
    """)
    c.diagram("memory-budget", "The memory budget: where the limit comes from, and what happens past it")
    c.md("""
        Past that limit the planner tries methods that need less memory. A 40-qubit chain would need
        8 TB as a state vector, but the chain entangles each qubit only with its neighbours, so an
        exact MPS needs a few tens of kilobytes. The 100 shots rule out the light cone, which cannot
        draw samples:
    """)
    c.circuit(chain(40, 2), t=0.3)
    c.run(observable="Z0 Z39 + Z20", shots=100)
    c.md("""
        ## Taking turns on the GPU

        A big simulation can fill the GPU and take minutes, so runs take turns: each is a job that
        waits for the GPU, reports progress while it runs and can be stopped part-way (**Run → Stop**,
        or `I I` in command mode). A run stopped part-way comes back labelled **stopped**, with how far it got.
    """)
    c.diagram("jobs-and-gpu", "Jobs and the GPU: who asks for it, one lock per process, progress and stop")
    c.md("""
        **Try this:** in the first circuit, change `qreg q[22];` to `qreg q[36];` (the gates still
        only touch the first 22 qubits). The plan line now says *lightcone*, with the same answer.
        Then force `statevector` in the run cell's settings and read the refusal: 36 qubits would
        need 512 GB.

        **Next:** *Searching for better circuits, and what is kept*.
    """)
