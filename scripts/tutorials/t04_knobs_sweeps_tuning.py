"""Tutorial 4: writing and running, named angles, sweeps, and the tuning loop by hand."""
TITLE = "Knobs, sweeps and tuning"
SUMMARY = "A gate angle as a named knob with a slider, a sweep across it, and finding the best setting"

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'


def cells(c):
    c.md("""
        # Knobs, sweeps and tuning

        Every run has the same shape: a **circuit** (what to do), a **request** (an observable to
        average, shots to draw, or both) and **options** (noise, a method to force). What comes back
        is always a number with a label saying how exact it is. Python, this notebook, the AI chat
        and outside AI clients all make that same call.
    """)
    c.diagram("writing-and-running", "Writing and running a program: three ways to write a circuit, one call to run it")
    c.md("""
        ## A gate with a knob

        Write a name instead of a number for an angle, here `theta`, and the circuit stands for a
        whole family of circuits. The circuit cell gives every name a **slider**; the value travels
        with each run. RX(theta) turns a qubit from surely 0 (theta = 0) to surely 1 (theta = π),
        and the average of Z0 follows cos(theta).
    """)
    c.diagram("parameters-and-sweeps", "Knobs and sweeps: a circuit with a named angle, run at one value or across a grid")
    c.circuit(HEAD + "qreg q[1];\nrx(theta) q[0];", theta=1.0)
    c.run(observable="Z0")
    c.md("""
        With theta = 1.0 the answer is cos(1) ≈ 0.540. Drag the slider and rerun: the answer is
        marked *stale* the moment the knob moves, so an old number is never mistaken for the new one.

        ## A sweep: every value on a grid

        A sweep cell asks the same question at many values of one knob and draws the curve; when
        the circuit fits in memory, every point runs at once in one batched pass. Click a point on
        the curve to set the slider to that value.
    """)
    c.sweep(observable="Z0", param="theta", start=0, stop=3.141592653589793, points=41)
    c.md("""
        ## Tuning: the loop behind most quantum algorithms

        Useful programs are a fixed pattern of gates whose angles are tuned for the problem. With one
        or two knobs a sweep shows the whole landscape and you read the best value off the chart.
        With many knobs an **optimiser** turns them instead, while the simulator scores each setting;
        qtless also computes every knob's slope at once, which makes each step cheap.
    """)
    c.diagram("variational-loop", "The tuning loop: an optimiser turns the knobs while the simulator scores each setting")
    c.md("""
        Two knobs on two entangled qubits: the score `Z0 Z1 + 0.5 Z0` mixes "agree" with "qubit 0
        is 0". Sweep `a` with `b` held at its slider value, move `b`, sweep again: you are running the
        tuning loop by hand.
    """)
    c.circuit(HEAD + "qreg q[2];\nry(a) q[0];\ncx q[0], q[1];\nry(b) q[1];", a=0.5, b=2.0)
    c.sweep(observable="Z0 Z1 + 0.5 Z0", param="a", start=0, stop=3.141592653589793, points=41)
    c.md("""
        **Try this:** find the `a` and `b` that make the score smallest. (Hint: the smallest value
        is −1.5: the two bits disagree and qubit 0 reads 1.) Then ask the AI pane *"Optimise a and b to minimise the last sweep's
        observable"*: it runs the same loop with the `optimize` tool.

        **Next:** *MaxCut with QAOA*: a real problem solved with exactly this loop.
    """)
