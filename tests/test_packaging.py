"""Packaging pins: single-sourced version and the pip hint beside every uv hint."""
import importlib.metadata
import re
from pathlib import Path

import qtless

PKG = Path(qtless.__file__).parent


def test_metadata_version_matches_attribute():
    assert importlib.metadata.version("qtless") == qtless.__version__


def test_every_uv_extra_hint_has_a_matching_pip_hint():
    hits = 0
    for path in PKG.rglob("*.py"):
        lines = path.read_text().splitlines()
        for i, line in enumerate(lines):
            for extra in re.findall(r"uv sync --extra ([\w-]+)", line):
                hits += 1
                window = " ".join(lines[i:i + 3])  # the hint may wrap onto the next lines
                pip = re.findall(r"pip install 'qtless\[([^\]]+)\]'", window)
                assert pip, f"{path.name}:{i + 1} has no pip hint"
                assert any(extra in p.split(",") for p in pip), f"{path.name}:{i + 1}: {extra} not in {pip}"
    assert hits
