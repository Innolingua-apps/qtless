"""Tutorial 2: what a qubit holds, why simulating many is hard, and what gates do."""
TITLE = "Qubits and gates"
SUMMARY = "A qubit as two numbers, reading gives a random bit, gates that turn the numbers, and interference"

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'


def cells(c):
    c.md("""
        # Qubits and gates

        No quantum background needed. A **bit** is 0 or 1. A **qubit** holds two numbers instead:
        the *amplitude* of 0 and the *amplitude* of 1, written (a, b). Reading it gives one plain
        bit at random: 0 with chance |a|², 1 with chance |b|². After that the two numbers are gone,
        so to learn the chances you prepare and read it many times: **shots**.
    """)
    c.diagram("bits-and-qubits", "Bits and qubits: a qubit holds two numbers, and reading it gives one random bit")
    c.md("""
        ## A qubit that is a fair coin

        Every qubit starts at 0, that is (1, 0). The **H** gate turns it into (0.71, 0.71): reading
        it gives 0 or 1 half the time each. Run the cell: the counts split roughly 50/50, and the
        average of **Z0** (+1 for a 0, −1 for a 1) is exactly 0.
    """)
    c.circuit(HEAD + "qreg q[1];\nh q[0];")
    c.run(observable="Z0", shots=1000)
    c.md("""
        ## Gates turn the numbers

        A gate never reads a qubit; it reshuffles and turns its amplitudes, and can always be
        undone. **X** swaps a and b (a NOT), **H** mixes them, **Z** flips the sign of b, and the
        rotations **RX, RY, RZ** turn them by an angle you choose.
    """)
    c.diagram("gates", "Gates: one-qubit gates, two-qubit gates, and interference in two steps")
    c.md("""
        ## Interference: H, then H again

        A coin flipped twice is still random. A qubit is not: after a second H the two routes to
        "1" cancel (0.71 × 0.71 − 0.71 × 0.71 = 0) and the qubit is surely 0 again. Run it: every
        one of the 1000 shots reads `0`, and Z0 is exactly 1.
    """)
    c.circuit(HEAD + "qreg q[1];\nh q[0];\nh q[0];")
    c.run(observable="Z0", shots=1000)
    c.md("""
        **Try this:** put `z q[0];` between the two H gates. The sign flip is invisible on its own,
        yet now every shot reads `1`: the minus sign decides which route survives.

        ## Why simulating many qubits is hard

        n qubits do not hold n pairs of numbers. They hold **one amplitude for every pattern of
        bits**: 2ⁿ numbers. Each extra qubit doubles the memory, so an exact list stops at about
        32 qubits on this machine.
    """)
    c.diagram("many-qubits", "Why simulating is hard: n qubits need 2^n numbers, so memory doubles with every qubit")
    c.md("""
        The circuit below puts 24 qubits in a fair coin each: 16.8 million patterns, all equally
        likely. The full list would take 128 MB, yet the answer needs a few kilobytes: H is a simple
        ("Clifford") gate that qtless can track without the list. Look at the **method** and the
        memory in the answer.
    """)
    c.circuit(HEAD + "qreg q[24];\nh q;")
    c.run(observable="Z0 Z23", shots=200)
    c.md("""
        **Try this:** add `t q[0];` to the circuit. One T gate is not Clifford, so the planner falls
        back to the full list of 2²⁴ amplitudes: compare the method, the memory and the time.

        **Next:** *Entanglement and measuring*: two qubits that each look random yet always agree.
    """)
