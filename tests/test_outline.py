"""The notebook outline a chat message carries in the IDE."""
import pytest

from qtless.ai.fake import scripted
from qtless.chat import Chats
from qtless.outline import OUTLINE_MAX_CHARS, notebook_outline
from qtless.store import Store

BELL = "OPENQASM 3.0;\ninclude \"stdgates.inc\";\nqubit[2] q;\nh q[0];\ncx q[0], q[1];\n"


def cell(id, kind, source="", **q):
    if kind == "markdown":
        return {"id": id, "type": "markdown", "source": source, "qtless": None}
    return {"id": id, "type": "raw", "source": source, "qtless": {"kind": kind, **q}}


def nb(cells, sel=0, path="bell.ipynb"):
    return {"path": path, "sel": sel, "cells": cells}


def test_one_line_per_cell_with_outputs():
    cells = [cell("m", "markdown", "# Bell pairs\nsome text"),
             cell("c", "circuit", BELL, params={}),
             cell("r", "run", circuit="c", observable="Z0 Z1",
                  output={"value": 1.0, "exactness": {"kind": "exact"}, "method": "statevector"}),
             cell("s", "sweep", circuit="c", observable="Z0", param="theta", start=0, stop=3.14, points=3,
                  output={"param": "theta", "x": [0, 1.57, 3.14], "y": [1, 0, -1], "exactness": "exact"})]
    text = notebook_outline(nb(cells, sel=2))
    lines = text.splitlines()
    assert lines[0] == '<notebook path="bell.ipynb" cells="4" selected="[3]">'
    assert lines[1] == "[1] markdown #m: # Bell pairs"
    assert lines[2].startswith("[2] circuit #c (3 lines): qubit[2] q; h q[0]; cx q[0], q[1]")
    assert lines[3] == "[3] run #r on [2]: <Z0 Z1> -> = 1 (exact), by statevector   <- selected"
    assert lines[4].startswith("[4] sweep #s on [2]: <Z0> over theta from 0 to 3.14, 3 points -> min -1 at theta=3.14, max 1 at theta=0")
    assert "Its circuit, cell [2]:\n```qasm\nOPENQASM 3.0;" in text  # a run cell's circuit in full
    assert text.endswith("</notebook>")


def test_stale_not_run_and_problems():
    cells = [cell("c", "circuit", "qubit[1] q;\nfoo q[0];\n"), cell("r", "run", circuit="c", observable="Z0"),
             cell("r2", "run", circuit="c", observable="Z0", output={"value": 0.5, "exactness": "exact"}),
             cell("r3", "run", circuit="gone", observable="Z0", output={"error": "circuit has an error"})]
    cells[0]["error"] = "unknown gate foo"
    cells[2]["stale"] = True
    text = notebook_outline(nb(cells, sel=0))
    assert "! unknown gate foo" in text
    assert "[2] run #r on [1]: <Z0> -> not run" in text
    assert "(stale: inputs changed since)" in text
    assert "[4] run #r3 on (no circuit)" in text
    probs = text[text.index("problems:"):]
    assert "[1] circuit error: unknown gate foo" in probs and "[4] run failed" in probs and "[4] run has no circuit" in probs
    assert "Selected cell [1] (circuit) in full:\n```qasm\nqubit[1] q;\nfoo q[0];\n```" in text


def test_no_selection_and_empty():
    assert 'selected="none"' in notebook_outline(nb([], sel=-1, path=None))
    assert "No cell is selected." in notebook_outline(nb([], sel=-1))
    assert 'path="untitled"' in notebook_outline({"cells": []})


def test_malformed_cells_do_not_break_it():
    cells = [{"id": "a", "type": "raw", "source": 3, "qtless": "x"}, "not a cell",
             {"id": "b", "type": "raw", "source": "", "qtless": {"kind": "run", "output": [1], "params": 5}},
             {"id": "c", "type": "raw", "source": "", "qtless": {"kind": "sweep", "output": {"x": [0], "y": [None]}}}]
    text = notebook_outline({"cells": cells, "sel": "1"})
    assert 'cells="3" selected="none"' in text and "[2] run #b on (no circuit)" in text and "no values" in text


def test_cut_keeps_selected_cell_and_neighbours():
    cells = [cell(f"m{i}", "markdown", f"note {i} " + "x" * 150) for i in range(200)]
    cells[100] = cell("c", "circuit", BELL)
    text = notebook_outline(nb(cells, sel=100))
    assert len(text) <= OUTLINE_MAX_CHARS
    assert "[100] markdown" in text and "[101] circuit #c" in text and "[102] markdown" in text
    assert "[1] markdown" not in text and "[200] markdown" not in text
    assert "cells left out" in text
    assert "Selected cell [101] (circuit) in full" in text and text.endswith("</notebook>")


def test_huge_selected_cell_is_cut_to_the_limit():
    big = "qubit[2] q;\n" + "h q[0];\n" * 5000
    for limit in (OUTLINE_MAX_CHARS, 3000):
        text = notebook_outline(nb([cell("c", "circuit", big)], sel=0), limit=limit)
        assert len(text) <= limit and text.endswith("</notebook>") and "left out" in text


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    return tmp_path


def test_the_outline_goes_in_front_when_it_changed(home):
    c = Chats(home, provider=scripted("echo")).new("ide")
    book = nb([cell("c", "circuit", BELL), cell("r", "run", circuit="c", observable="Z0 Z1")], sel=1)

    def said(message, notebook=None):
        return [e["text"] for e in c.send(message, notebook=notebook) if e["type"] == "text"][0]

    first = said("what does this give?", book)
    assert first.startswith('<notebook path="bell.ipynb" cells="2" selected="[2]">')
    assert first.endswith("</notebook>\n\nwhat does this give?")
    assert said("and now?", book) == "and now?"  # unchanged: not sent again
    book["cells"][1]["qtless"]["output"] = {"value": 1.0, "exactness": "exact"}
    assert "-> = 1 (exact)" in said("ran it", book)
    events = [e["type"] for t in Store(str(home)).chat_turns(c.id) for e in t["events"]]
    assert events.count("notebook") == 2
