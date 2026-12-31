"""qtless ships without traces of the private workspace it is built in: no tracker IDs, no private
paths, addresses or mailboxes, no mention of that repository or its files, and the tutorials end with the AI setup."""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TUT = ROOT / "qtless" / "web" / "tutorials"
SKIP = ("qtless/web/vendor/", "uv.lock")
BINARY = (".png", ".woff", ".woff2", ".ttf")
TRACES = re.compile(r"/(?:home|Users)/(?!you\b|user\b|me\b)[a-z][\w.-]*|\bI-\d{2,3}\b|\bharness\b|TASKS\.md|CLAUDE\.md"
                    # a tailnet address other than the made-up 100.100.1.x, a company mailbox, another organization
                    r"|\b100\.(?!100\.1\.)(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d+\.\d+(?!/)|@innolingua|\binnolingua-(?!apps\b)\w+", re.I)


def tracked_text_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / f for f in out.split("\n")
            if f and not f.startswith(SKIP) and not f.endswith(BINARY)
            and (ROOT / f).is_file() and ROOT / f != Path(__file__)]  # this file spells the patterns


def test_no_tracker_ids_private_paths_or_workspace_mentions():
    hits = []
    for f in tracked_text_files():
        for i, line in enumerate(f.read_text(errors="replace").split("\n"), 1):
            for m in TRACES.finditer(line):
                hits.append(f"{f.relative_to(ROOT)}:{i}: {m.group(0)}")
    assert not hits, "\n".join(hits)


def test_the_tutorials_end_with_ai_setup():
    index = json.loads((TUT / "index.json").read_text())
    last = index["chapters"][-1]["tutorials"][-1]
    assert last["id"] == "ai-setup" and last["file"] == "11-ai-setup.ipynb"
    assert not list(TUT.glob("12-*.ipynb"))
    assert not list((ROOT / "scripts" / "tutorials").glob("t12_*.py"))


def test_every_picture_belongs_to_a_tutorial():
    named = set()
    for f in TUT.glob("*.ipynb"):
        named |= set(re.findall(r"tutorials/img/([\w-]+)\.svg", f.read_text()))
    orphans = sorted(p.stem for p in (TUT / "img").glob("*.svg") if p.stem not in named)
    assert not orphans, orphans
