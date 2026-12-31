"""Tutorial 5: MaxCut as a score, the QAOA circuit, and tuning its two knobs."""
TITLE = "MaxCut with QAOA"
SUMMARY = "Splitting a graph in two as a score to minimise, the standard QAOA circuit, and the best cut"

# the 4-dot graph of the diagram: a ring 0-1-2-3-0 plus the diagonal 0-2
EDGES = [(0, 1), (1, 2), (2, 3), (3, 0), (0, 2)]
COST = " + ".join(f"Z{a} Z{b}" for a, b in EDGES)
QAOA = ('OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[4];\nh q;\n'
        + "".join(f"rzz(2*gamma) q[{a}], q[{b}];\n" for a, b in EDGES) + "rx(2*beta) q;")


def cells(c):
    c.md("""
        # MaxCut with QAOA

        **MaxCut**: put every dot of a graph in one of two groups so that as many lines as possible
        join different groups. With n dots there are 2ⁿ splits to try, so big graphs are hard; it is
        the problem qtless's *Search* works on.
    """)
    c.diagram("maxcut-qaoa", "A worked problem: MaxCut with QAOA")
    c.md("""
        ## The score

        Each dot becomes a qubit (bit 0 = one group, bit 1 = the other). For a line between dots a
        and b, **Za Zb** reads +1 if they are in the same group and −1 if the line is cut. So the
        score

        $$C = \\sum_{\\text{lines}} Z_a Z_b = Z_0Z_1 + Z_1Z_2 + Z_2Z_3 + Z_3Z_0 + Z_0Z_2$$

        gets smaller as the cut gets bigger: **expected cut = (5 − ⟨C⟩) / 2** for this graph of
        5 lines. The best split cuts 4 of the 5 lines, so the best possible ⟨C⟩ is −3.

        ## The QAOA circuit

        H on every qubit makes every split equally likely; **RZZ(2γ)** on every line turns each split
        by an angle set by its score; **RX(2β)** mixes the splits so good ones gain weight. One
        layer, two knobs: γ (gamma) and β (beta).
    """)
    c.circuit(QAOA, gamma=0.4, beta=-0.3)
    c.run(observable=COST)
    c.md("""
        The run gives ⟨C⟩ at the sliders' values. Now sweep gamma with beta held:
    """)
    c.sweep(observable=COST, param="gamma", start=0, stop=1.5707963267948966, points=31)
    c.md("""
        Click the lowest point to set gamma there, then sweep beta:
    """)
    c.sweep(observable=COST, param="beta", start=-1.5707963267948966, stop=0, points=31)
    c.md("""
        ## Reading the best cut

        With good angles, sample the circuit: the most frequent patterns are the best splits.
        `0101` and `1010` (dots 0 and 2 in one group, 1 and 3 in the other) cut 4 lines.
    """)
    c.run(shots=2000)
    c.md("""
        **Try this:**
        1. Compute the expected cut from your best ⟨C⟩ with (5 − ⟨C⟩)/2. One layer gets to about
           ⟨C⟩ = −1.46 (γ ≈ 0.26, β ≈ −0.31), an expected cut of 3.2 out of 4; the last tutorial is
           about circuit patterns that get closer.
        2. Add a second layer (copy the RZZ and RX lines with new names `gamma2`, `beta2`) and
           tune again.

        **Next:** *How far to trust a number*: what the labels on every answer promise.
    """)
