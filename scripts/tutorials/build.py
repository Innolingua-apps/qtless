"""Build the IDE's tutorial notebooks into qtless/web/tutorials/.

Each tutorial is a function in a t<NN>_*.py module beside this file that returns a list of
cells made with the helpers below; CHAPTERS orders them. The pictures are the committed
img/*.svg; --diagrams <dir> refreshes the ones a tutorial names from a folder of exported SVGs.

    python scripts/tutorials/build.py [--diagrams <dir>] [--out qtless/web/tutorials]

tests/test_tutorials.py rebuilds into a temporary folder and compares, so edit the modules,
not the .ipynb files.
"""
from __future__ import annotations

import argparse
import importlib
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT), str(HERE.parent)]  # qtless, and this folder as the `tutorials` package
from qtless import notebook as nbf  # noqa: E402

OUT = ROOT / "qtless" / "web" / "tutorials"

# chapter title -> modules, in reading order; each module has TITLE, SUMMARY and cells()
CHAPTERS: list[tuple[str, list[str]]] = [
    ("Getting started", ["t01_first_run"]),
    ("Quantum basics", ["t02_qubits_and_gates", "t03_entanglement_and_measuring"]),
    ("Quantum programming", ["t04_knobs_sweeps_tuning", "t05_maxcut_qaoa"]),
    ("Simulators", ["t06_trusting_a_number", "t07_simulation_methods"]),
    ("Under the hood", ["t08_will_it_fit", "t09_search_and_store"]),
    ("Behind the scenes", ["t10_ways_in", "t11_ai_setup"]),
]


# ---- cell helpers: stable ids so a rebuild gives the same file
class Cells:
    def __init__(self, slug: str):
        self.slug, self.n, self.cells = slug, 0, []

    def _id(self) -> str:
        self.n += 1
        return f"{self.slug[:12]}-{self.n:02d}"

    def md(self, text: str):
        self.cells.append(nbf.markdown_cell(_unwrap(_dedent(text)), id=self._id()))

    def diagram(self, name: str, alt: str):
        self.md(f"![{alt}](tutorials/img/{name}.svg)")

    def circuit(self, qasm: str, **params):
        self.cells.append(nbf.circuit_cell(_dedent(qasm).strip() + "\n", params, id=self._id()))

    def run(self, **settings):
        self.cells.append(nbf.run_cell(id=self._id(), **settings))

    def sweep(self, **settings):
        self.cells.append(nbf.sweep_cell(id=self._id(), **settings))


def _dedent(text: str) -> str:
    lines = text.strip("\n").split("\n")
    pad = min((len(l) - len(l.lstrip()) for l in lines if l.strip()), default=0)
    return "\n".join(l[pad:] for l in lines).strip()


BLOCK = re.compile(r"(```|\||([-*+]|\d+[.)])\s|#{1,6}\s|>|\$\$)")


def _unwrap(text: str) -> str:
    """Join the lines a paragraph or list item was wrapped onto: the IDE's markdown shows a newline
    inside a paragraph as a line break. Block starts, headings, tables, code and display maths keep
    their lines."""
    out: list[str] = []
    fence = None  # inside ``` or $$: lines are kept as they are
    for line in text.split("\n"):
        t = line.strip()
        if fence:
            out.append(line)
            if t == fence:
                fence = None
            continue
        if t in ("```", "$$") or t.startswith("```"):
            fence = "```" if t.startswith("```") else "$$"
            out.append(line)
            continue
        prev = out[-1].strip() if out else ""
        joins = t and prev and not BLOCK.match(t) and not re.match(r"(#{1,6}\s|\||```|\$\$)", prev)
        if joins:
            out[-1] = out[-1].rstrip() + " " + t
        else:
            out.append(line)
    return "\n".join(out)


IMG = re.compile(r"!\[[^\]]*\]\(tutorials/img/([\w-]+)\.svg\)")


def build(out: Path = OUT, diagrams: Path | None = None) -> dict:
    """Write every tutorial and index.json into `out`; returns the index."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "img").mkdir(exist_ok=True)
    index = {"chapters": []}
    for title, mods in CHAPTERS:
        chapter = {"title": title, "tutorials": []}
        for name in mods:
            mod = importlib.import_module(f"tutorials.{name}")
            slug = name.split("_", 1)[1].replace("_", "-")
            cells = Cells(slug)
            mod.cells(cells)
            nb = nbf.new_notebook(cells.cells)
            file = f"{name[1:3]}-{slug}.ipynb"
            (out / file).write_text(nbf.dumps(nb))
            for img in sorted({m for c in cells.cells if c["cell_type"] == "markdown" for m in IMG.findall(c["source"])}):
                if diagrams is not None:
                    shutil.copyfile(diagrams / f"{img}.svg", out / "img" / f"{img}.svg")
            chapter["tutorials"].append({"id": slug, "title": mod.TITLE, "summary": mod.SUMMARY, "file": file})
        index["chapters"].append(chapter)
    (out / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    return index


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--diagrams", type=Path, help="copy the named diagram SVGs from this folder")
    a = ap.parse_args(argv)
    index = build(a.out, a.diagrams)
    n = sum(len(c["tutorials"]) for c in index["chapters"])
    print(f"wrote {n} tutorials to {a.out}")


if __name__ == "__main__":
    main()
