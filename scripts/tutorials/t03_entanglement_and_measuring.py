"""Tutorial 3: entanglement, and the two ways to get an answer out (shots and averages)."""
TITLE = "Entanglement and measuring"
SUMMARY = "Each bit random yet always agreeing, shots versus an exact average, and observables as questions"

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'


def cells(c):
    c.md("""
        # Entanglement and measuring

        ## Reading a circuit

        Each horizontal line in a drawing is one qubit, time runs left to right and every qubit
        starts at 0. A dot joined to ⊕ is a **CNOT**: "if the dot's qubit reads 1, flip the other",
        applied to every pattern at once.
    """)
    c.diagram("entanglement", "Reading a circuit, and entanglement: each bit is random, yet they always agree")
    c.circuit(HEAD + "qreg q[2];\nh q[0];\ncx q[0], q[1];")
    c.md("""
        After H, qubit 0 is a coin: patterns 00 and 10. The CNOT turns 10 into 11. Run the cell:
        the counts show only `00` and `11`. **Z0** (qubit 0 alone) averages 0, a fair coin, but
        **Z0 Z1** (+1 when the bits agree) is exactly 1: they always agree. Neither qubit has its own
        pair of numbers any more; that is **entanglement**.
    """)
    c.run(observable="Z0 Z1 + Z0", shots=1000)
    c.md("""
        The observable above is a sum, `Z0 Z1 + Z0`, so its average is 1 + 0 = 1. Change it to
        `Z0` alone, then `Z1`, then `Z0 Z1`, and rerun to see each part.

        ## Two ways to get an answer out
    """)
    c.diagram("measuring", "Getting answers out: counting shots versus computing the average of an observable")
    c.md("""
        - **Shots** run the program and read every qubit, many times. Each shot ends in one random
          pattern; counts approach the true chances only like 1/√shots. This is all real hardware
          can give you. A run with shots and no observable is labelled **sampled**.
        - **An observable's average** is computed straight from the amplitudes: no shot noise.
          The label is **exact** (or *bounded* / *estimated* on very large circuits). Ask for both,
          as the cells here do, and you get the exact average plus the counts.

        The same entangled pair on five qubits (a *GHZ* state): only `00000` and `11111` ever appear.
        Ask for the average of `X0 X1 X2 X3 X4`, a question about the qubits "turned sideways":
        it is exactly 1, something no single pattern count shows.
    """)
    c.circuit(HEAD + "qreg q[5];\nh q[0];\ncx q[0], q[1];\ncx q[1], q[2];\ncx q[2], q[3];\ncx q[3], q[4];")
    c.run(observable="X0 X1 X2 X3 X4", shots=500)
    c.md("""
        **Try this:** set shots to 50, then 5000, and watch how close the two counts come to half
        and half. The average does not move: it was never sampled.

        **Next:** *Knobs, sweeps and tuning*: gates with an angle you can turn.
    """)
