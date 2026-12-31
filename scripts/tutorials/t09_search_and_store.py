"""Tutorial 9: the MaxCut search loop, autonomous search runs, the chat, and the store."""
TITLE = "Searching for better circuits, and what is kept"
SUMMARY = "Recipes, suites and evaluations; the search loop by hand, by chat and on its own; the store that remembers every run"

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'
N = 8
EDGES = [(i, (i + 1) % N) for i in range(N)]
QAOA8 = HEAD + f"qreg q[{N}];\nh q;\n" + "".join(f"rzz(2*gamma) q[{a}], q[{b}];\n" for a, b in EDGES) + "rx(2*beta) q;"
COST = " + ".join(f"0.5*Z{a} Z{b}" for a, b in EDGES)


def cells(c):
    c.md("""
        # Searching for better circuits, and what is kept

        *MaxCut with QAOA* tuned one circuit on one graph. The **search** asks a bigger question: is
        there a circuit pattern that finds bigger cuts than QAOA, on graphs it has never seen? Five
        kinds of record keep the answer fair and checkable.
    """)
    c.diagram("search-objects", "The search's records: recipe, suite, evaluation, candidate and decision")
    c.md("""
        - **Recipe**: a circuit pattern for any graph: steps on every dot or every line, a layer
          repeated p times. QAOA itself is the reference recipe.
        - **Suite**: a frozen set of graphs with their best cuts, split into **dev** (to try ideas on)
          and **held_out** (to confirm an idea did not just fit the dev graphs).
        - **Evaluation**: a recipe scored on a suite's split: for each graph, tune the knobs and score
          cut ÷ best cut.
        - **Candidate** and **decision**: who proposed a recipe and why, and whether it was kept.

        ## The loop

        Every step is one qtless tool, the same for a person, an AI client over MCP, the chat in the
        IDE, or an autonomous search run.
    """)
    c.diagram("search-loop", "The search loop: propose, validate, add, evaluate on dev, compare, confirm on held_out, decide")
    c.md("""
        In the IDE, the AI pane on the right holds the chat (**View › Panes › AI**). Ask the model
        to run a step for you: it uses the same tools, and every number it quotes carries its label.
    """)
    c.diagram("chat-turn", "One chat turn: what the model is given, the tools it may call, and how a notebook change is proposed")
    c.md("""
        A **search run** hands the whole loop to an AI model for hours, inside hard caps on dollars,
        hours and rounds. Every decision it makes waits for a person to accept or overturn it. Start,
        follow and review one under **AI → Search runs…**.
    """)
    c.diagram("search-run", "A search run: starting it, its caps, rounds, and the person's review")
    c.md("""
        ## What is kept

        The store is one file on this machine that remembers every recorded run and everything the
        search decided. Important records are **locked**: the database itself refuses to change them.
    """)
    c.diagram("store-model", "The store: projects, runs, search records and chats, and which of them may change")
    c.md(f"""
        Every Run and Sweep cell in the IDE is recorded. This one repeats the run the next picture
        follows: QAOA on a ring of {N} dots, with γ = β = 0.5, answer 1.6536. The cost is written with weights ½ so the value is the
        number of lines *not* cut minus the number cut, halved.
    """)
    c.circuit(QAOA8, gamma=0.5, beta=0.5)
    c.run(observable=COST)
    c.diagram("recorded-run", "A recorded run: what is written, what the run row holds, and how to find, annotate, compare and repeat it")
    c.md("""
        Open **Explorer → Runs** to find the run you just made, newest first. *Insert* puts it in the
        notebook; *Open circuit* opens its circuit in a new notebook. A run never changes: a correction is a new note.

        **Try this:** run the last cell twice with different γ, then find both in the Runs list; in the
        chat, ask the model to compare them (it uses `runs_compare`). In the chat, ask *"evaluate QAOA
        on 3reg-small dev at p = 1"* and watch the tools it calls.

        Next, *Behind the scenes* shows the other ways into qtless and how it is put together.
    """)
