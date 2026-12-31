"""Tutorial 7: each simulation method on a circuit it suits, forced and then on auto."""
TITLE = "Simulation methods"
SUMMARY = "State vector, stabilizer, light cone, MPS, tensor network and Pauli propagation, each on a circuit it suits"

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'


def ghz(n):
    return HEAD + f"qreg q[{n}];\nh q[0];\n" + "".join(f"cx q[{i}], q[{i + 1}];\n" for i in range(n - 1))


def brick(n, layers, gate="cz"):
    """RY on every qubit then a 2-qubit gate on neighbouring pairs, alternating offset."""
    out = HEAD + f"qreg q[{n}];\n"
    for layer in range(layers):
        out += "ry(t) q;\n" + "".join(f"{gate} q[{i}], q[{i + 1}];\n" for i in range(layer % 2, n - 1, 2))
    return out


def cells(c):
    c.md("""
        # Simulation methods

        An exact list of amplitudes stops at about 32 qubits. Every other method gets past that wall
        by spotting **structure** in the circuit or the question. Each section below shows one method
        on a circuit it is made for: first forced, so you see it work, then on `auto`, so you see what
        the planner picks by itself (not always the same method). Watch the plan line under each run
        cell as well as the answer.

        ## State vector: any circuit that fits

        One amplitude per pattern of bits; every gate is one sweep over all of them. Exact for any
        circuit, but memory doubles per qubit.
    """)
    c.diagram("statevector", "The state-vector method: one slot per pattern of bits, gates that mix slots in pairs")
    c.circuit(brick(20, 6), t=0.3)
    c.run(observable="Z0 Z19 + X10", method="statevector")
    c.md("""
        ## Stabilizer: Clifford circuits of any size

        If every gate is a Clifford gate (H, S, CNOT, CZ, X, Y, Z), the state is pinned down by n
        short rules instead of 2ⁿ numbers. A 200-qubit GHZ state is exact in milliseconds:
    """)
    c.diagram("stabilizer", "The stabilizer method: a short table of rules replaces 2^n numbers")
    c.circuit(ghz(200))
    c.run(observable="Z0 Z199", shots=100, method="stabilizer")
    c.run(observable="Z0 Z199")
    c.md("""
        ## Light cone: a local question on a wide, shallow circuit

        To ask about one qubit, only the gates that can reach it matter. On 80 qubits and 4 layers,
        the question about qubit 40 needs a cone of at most six qubits, not 80:
    """)
    c.diagram("lightcone", "The light-cone method: simulate only the gates that can reach the measured qubit")
    c.circuit(brick(80, 4), t=0.6)
    c.run(observable="Z40", method="lightcone")
    c.run(observable="Z40")
    c.md("""
        ## MPS: many qubits with little entanglement

        A chain of small tables, one per qubit, whose links grow with entanglement. Nearest-neighbour
        gates on a line keep the links small, so 60 qubits are cheap. Without a bond limit it is exact.
    """)
    c.diagram("mps", "The MPS method: the state as a chain of small tables whose link sizes measure entanglement")
    c.circuit(brick(60, 4, "cx"), t=0.4)
    c.run(observable="Z0 Z59 + Z30", method="mps")
    c.md("""
        On `auto` with only that question, the planner would use the light cone (each term reaches at
        most eight qubits). Ask for 100 shots as well and the light cone is out, since it cannot draw
        samples: the planner proves the links never grow past 4 and picks an exact MPS.
    """)
    c.run(observable="Z0 Z59 + Z30", shots=100)
    c.md("""
        ## Tensor network: contract the circuit with its mirror

        Every gate becomes a small table; the average is the circuit joined to its mirror through the
        question, and a good merge order keeps every in-between table small. It runs on the GPU
        (NVIDIA's cuTensorNet); on `auto` the planner reaches for it when the other methods do not fit.
    """)
    c.diagram("tensornet", "The tensor-network method: gates become tables joined by wires")
    c.md("""
        ## Pauli propagation: carry the question backward

        Instead of the state, the question travels backward through the circuit as a weighted list of
        Pauli strings. Clifford gates rename strings; rotations split them; small weights can be
        dropped with a guaranteed bound. Here on 100 qubits, exact because nothing is dropped:
    """)
    c.diagram("pauliprop", "The Pauli-propagation method: carry the question backward as weighted strings")
    c.circuit(brick(100, 3), t=0.2)
    c.run(observable="Z50", method="pauliprop")
    c.md("""
        On `auto` this shallow circuit goes to the light cone again (four qubits reach qubit 50). The
        planner keeps Pauli propagation for wide, deep circuits where every other method has stopped,
        and for noise, as in *How far to trust a number*.
    """)
    c.run(observable="Z50")
    c.md("""
        **Try this:** force `statevector` on the 200-qubit GHZ circuit: the planner refuses, and its
        message says how much memory that would need. Then add `t q[0];` to that circuit: no longer
        Clifford, so `stabilizer` refuses too, but `auto` still answers. Which method does it pick?

        **Next:** *Will it fit?*: how the planner decides, before anything runs.
    """)
