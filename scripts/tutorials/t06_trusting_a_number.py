"""Tutorial 6: the methods at a glance, the exactness labels, and noise."""
TITLE = "How far to trust a number"
SUMMARY = "The same question answered exact, bounded, estimated and sampled, and what each label promises"

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'
# a 12-qubit ring: RY on every qubit, then RZZ on every neighbouring pair, twice
RING = HEAD + "qreg q[12];\n" + "".join(
    "ry(a) q;\n" + "".join(f"rzz(b) q[{i}], q[{(i + 1) % 12}];\n" for i in range(12)) for _ in range(2)) + "ry(a) q;"
ASK = "Z0 Z1 + Z5 Z6 + X3"


def cells(c):
    c.md("""
        # How far to trust a number

        qtless has eight ways to compute an answer. Each keeps something different in memory, suits
        different circuits and stops somewhere different; the planner tries them in a fixed order and
        takes the first that fits. Whatever it picks, **every number comes back with a label**.
    """)
    c.diagram("engines-overview", "Every simulation method at a glance: what each keeps, what it is good for, what stops it, its label")
    c.diagram("exactness-labels", "How far to trust a number: exact, bounded, estimated, sampled and stopped")
    c.md("""
        - **exact**: right to every printed digit (up to computer rounding).
        - **bounded**: guaranteed within the bound shown, proven from what was dropped.
        - **estimated**: an average of random runs, with a standard error (no hard guarantee).
        - **sampled**: counted from shots; shot noise about 0.5/√shots.

        One circuit, four answers. A 12-qubit ring where every pair of neighbours is linked:
    """)
    c.circuit(RING, a=0.7, b=0.4)
    c.md("**Exact.** 12 qubits fit easily in a state vector, so `auto` answers exactly:")
    c.run(observable=ASK)
    c.md("""
        **Bounded.** Force *Pauli propagation* and let it drop every term whose weight falls under
        0.01 (*noise and accuracy → min_coeff*). The answer moves a little. The label gives a bound
        the true value is certainly within, and a smaller typical error that is only an estimate.
        Compare both with the exact value above.
    """)
    c.run(observable=ASK, method="pauliprop", accuracy={"max_bond": None, "min_coeff": 0.01})
    c.md("""
        **Sampled.** Shots only: the counts carry shot noise, and the run's label says so.
    """)
    c.run(shots=1000)
    c.md("""
        ## Noise

        Real hardware is noisy. qtless can add three kinds of noise; the notebook's run cell offers
        **depolarizing** noise: after each gate, each qubit it touched gets a random kick with
        probability p. Noise picks the method before the planner looks at the circuit.
    """)
    c.diagram("noise", "Noise: depolarizing, amplitude damping and readout error, and which method each goes to")
    c.md("""
        With p = 0.01 and an average only, *Pauli propagation* shrinks each term's weight per kick and
        stays exact for this noise model. Every value drifts towards 0: the qubits forget.
    """)
    c.run(observable=ASK, noise=0.01)
    c.md("""
        **Estimated.** Noise with shots needs *trajectories*: many random noisy runs, averaged. The
        average comes back with a standard error: about two runs in three land within it.
    """)
    c.run(observable=ASK, shots=400, noise=0.01, method="trajectories")
    c.md("""
        **Try this:** raise the noise to 0.05 and rerun the last two cells; lower `min_coeff` to
        0.001 in the bounded cell and watch the bound shrink and the time grow.

        **Next:** *Simulation methods*: each method on a circuit it is made for.
    """)
