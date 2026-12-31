"""The IDE's tutorials: the committed notebooks are what scripts/tutorials/build.py writes, every
picture they show is there, and every run and sweep cell runs."""
import json
import sys
import threading
import types
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from qtless import notebook as nbf
from qtless import server
from qtless.web_routes import sim

ROOT = Path(__file__).resolve().parents[1]
TUT = ROOT / "qtless" / "web" / "tutorials"
sys.path.insert(0, str(ROOT / "scripts" / "tutorials"))
import build  # noqa: E402


def notebooks():
    index = json.loads((TUT / "index.json").read_text())
    return [t for c in index["chapters"] for t in c["tutorials"]]


def run_cells(nb):
    """Run every run and sweep cell the way the IDE does (Notebook.inputs): the circuit cell
    above it, that cell's parameter values, the cell's settings. Returns the results."""
    out, circ = [], None
    for cell in nb["cells"]:
        kind, q = nbf.kind(cell), cell["metadata"].get("qtless", {})
        if kind == "circuit":
            circ = cell
        if kind not in ("run", "sweep"):
            continue
        assert circ is not None, f"{cell['id']}: no circuit above"
        params = dict(circ["metadata"]["qtless"].get("params") or {})
        body = {"qasm": circ["source"], "observable": (q.get("observable") or "").strip(), "params": params}
        if kind == "run":
            body.update(shots=q.get("shots"), depolarizing=q.get("noise") or 0, method=q.get("method") or "auto",
                        max_bond=(q.get("accuracy") or {}).get("max_bond"), min_coeff=(q.get("accuracy") or {}).get("min_coeff"),
                        seed=7)
            out.append((cell["id"], sim.api_run(body)))
        else:
            params.pop(q["param"], None)
            body.update(param=q["param"], start=q["start"], stop=q["stop"], points=q["points"])
            out.append((cell["id"], sim.api_sweep(body)))
    return out


def test_the_committed_tutorials_are_the_builders_output(tmp_path):
    build.build(tmp_path)
    assert json.loads((tmp_path / "index.json").read_text()) == json.loads((TUT / "index.json").read_text())
    for t in notebooks():
        assert (tmp_path / t["file"]).read_text() == (TUT / t["file"]).read_text(), f"{t['file']}: rebuild it"


def test_every_tutorial_loads_and_its_pictures_exist():
    ids = [t["id"] for t in notebooks()]
    assert len(ids) == len(set(ids))
    for t in notebooks():
        assert t["title"] and t["summary"], t
        nb = nbf.loads((TUT / t["file"]).read_text())
        for cell in nb["cells"]:
            for img in build.IMG.findall(cell["source"]) if cell["cell_type"] == "markdown" else []:
                assert (TUT / "img" / f"{img}.svg").is_file(), f"{t['file']}: missing img/{img}.svg"


READING_ONLY = {"11-ai-setup.ipynb"}  # tutorials meant to be read, with no cell to run


@pytest.mark.parametrize("file", [t["file"] for t in notebooks()] or [pytest.param(None, marks=pytest.mark.skip("no tutorials yet"))])
def test_every_run_and_sweep_cell_runs(file):
    results = run_cells(nbf.loads((TUT / file).read_text()))
    if file in READING_ONLY:
        assert not results, f"{file} has cells to run; take it off READING_ONLY"
    else:
        assert results, f"{file} has nothing to run"


def test_markdown_lines_wrapped_in_the_source_are_joined():
    """The IDE renders a newline inside a paragraph as a line break, so wrapped source lines are joined;
    blocks (lists, headings, display maths, code, tables) keep their lines."""
    src = """
        # Title
        one paragraph
        wrapped twice
        and again

        - an item
          that wraps
        - a second item
        1. numbered
           and wrapped
        $$
        x = 1
        $$
        $$y = 2$$
        | a | b |
        | - | - |
        ```
        keep
        these
        ```
    """
    c = build.Cells("wrap")
    c.md(src)
    text = c.cells[0]["source"]
    assert (text if isinstance(text, str) else "".join(text)) == "\n".join([
        "# Title", "one paragraph wrapped twice and again", "", "- an item that wraps", "- a second item",
        "1. numbered and wrapped", "$$", "x = 1", "$$", "$$y = 2$$", "| a | b |", "| - | - |", "```", "keep", "these", "```"])


def test_the_builder_writes_stable_ids_pictures_and_the_index(tmp_path, monkeypatch):
    mod = types.ModuleType("tutorials.t01_tiny")
    mod.TITLE, mod.SUMMARY = "Tiny", "One Bell pair"

    def cells(c):
        c.md("""
            # Tiny
            A Bell pair.
        """)
        c.diagram("bell", "the circuit")
        c.circuit("""
            OPENQASM 2.0;
            include "qelib1.inc";
            qreg q[2];
            h q[0];
            ry(theta) q[1];
            cx q[0], q[1];
        """, theta=0.0)
        c.run(observable="Z0 Z1", shots=100)
        c.sweep(observable="Z0 Z1", param="theta", start=0, stop=3.14, points=5)
    mod.cells = cells
    monkeypatch.setitem(sys.modules, "tutorials.t01_tiny", mod)
    monkeypatch.setattr(build, "CHAPTERS", [("Basics", ["t01_tiny"])])
    pics = tmp_path / "pics"
    pics.mkdir()
    (pics / "bell.svg").write_text("<svg/>")
    index = build.build(tmp_path / "out", pics)
    assert index == {"chapters": [{"title": "Basics", "tutorials": [
        {"id": "tiny", "title": "Tiny", "summary": "One Bell pair", "file": "01-tiny.ipynb"}]}]}
    nb = nbf.loads((tmp_path / "out" / "01-tiny.ipynb").read_text())
    assert [c["id"] for c in nb["cells"]] == ["tiny-01", "tiny-02", "tiny-03", "tiny-04", "tiny-05"]
    assert nb["cells"][0]["source"] == "# Tiny\nA Bell pair."
    assert (tmp_path / "out" / "img" / "bell.svg").read_text() == "<svg/>"
    (run, r), (sweep, s) = run_cells(nb)
    assert abs(r["expectation"] - 1) < 1e-9 and r["shots"] == 100
    assert len(s["y"]) == 5 and abs(s["y"][0] - 1) < 1e-6  # the batched sweep is single precision


@pytest.fixture
def base():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_the_api_lists_the_tutorials_and_serves_their_files(base):
    with urllib.request.urlopen(base + "/api/tutorials", timeout=10) as r:
        assert json.loads(r.read()) == json.loads((TUT / "index.json").read_text())
    for t in notebooks()[:1]:
        with urllib.request.urlopen(f"{base}/tutorials/{t['file']}", timeout=10) as r:
            assert r.headers["Content-Type"] == "application/x-ipynb+json" and nbf.loads(r.read().decode())
    for bad in ("/tutorials/../server.py", "/tutorials/%2e%2e/%2e%2e/pyproject.toml"):
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + bad, timeout=10)
        assert e.value.code == 404
