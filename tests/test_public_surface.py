"""The public surface is declared (package docstring, README) and the rest says it is
internal; examples/ and bench/ import no private names; the quickstart is plain."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import qtless
from qtless import examples

ROOT = Path(qtless.__file__).resolve().parents[1]
SRC = ROOT / "qtless"
INTERNAL = ["tools/__init__.py", "server.py", "chat.py", "searchrun.py", "ai/__init__.py", "backends.py"]
SCRIPTS = ("qtless-server", "qtless-doctor", "qtless-mcp")


def docstring(path: Path) -> str:
    return ast.get_docstring(ast.parse(path.read_text())) or ""


def test_package_docstring_declares_the_surface():
    doc = qtless.__doc__
    assert "Public surface" in doc and "qtless.qasm" in doc and "qtless.store.Store" in doc
    assert all(s in doc for s in SCRIPTS) and "internal" in doc
    assert all(getattr(qtless, name) is not None for name in qtless.__all__)


def test_internal_modules_say_so():
    for name in INTERNAL:
        assert "Internal: not part of the public surface" in docstring(SRC / name), name


def test_readme_names_the_public_surface():
    readme = (ROOT / "README.md").read_text()
    arch = readme.split("## Architecture", 1)[1].split("\n## ", 1)[0]
    assert "Public surface" in arch and "qtless.qasm" in arch and "qtless.store.Store" in arch
    assert all(s in arch for s in SCRIPTS) and "internal" in arch


def test_examples_and_bench_import_no_private_names():
    bad = []
    for path in [*(ROOT / "examples").rglob("*.py"), *(ROOT / "bench").rglob("*.py")]:
        src = path.read_text()
        for m in re.finditer(r"^from qtless[\w.]* import ([^\n]+)", src, re.M):
            if re.search(r"(^|[\s,(])_\w+", m.group(1)):
                bad.append(f"{path.relative_to(ROOT)}: {m.group(0).strip()}")
        bad += [f"{path.relative_to(ROOT)}: {m.group(0)}" for m in re.finditer(r"qtless(?:\.\w+)*\._\w+", src)]
    assert bad == []


def test_quickstart_is_plain():
    src = (ROOT / "examples" / "quickstart.py").read_text()
    assert "sys.path" not in src and "rtx4090" not in src and "noqa" not in src
    assert src.startswith('"""Six circuits') and len(re.findall(r"^# \d+\.", src, re.M)) == 6
    assert "import qtless as ql" in src and "qf." not in src


def test_example_builders_are_public():
    assert examples.ghz(3).num_qubits == 3 and examples.qft(4).num_qubits == 4
    assert examples.qaoa(6, 2).parameters == ["gamma1", "beta1", "gamma2", "beta2"]
    assert examples.kicked_ising(2, 3, 2, 0.5).num_qubits == 6
    assert not [n for n in ("_ghz", "_qft", "_qaoa", "_kicked_ising") if hasattr(examples, n)]
