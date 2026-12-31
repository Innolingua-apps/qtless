"""Windows' legacy encoding (cp1252) is the default for files and redirected output there: the
package names an encoding for every text file, and results print without characters it lacks."""
import ast
from pathlib import Path

import pytest

import qtless as ql
from qtless.fmt import ex_text

PKG = Path(ql.__file__).parent


def _text_calls_without_encoding(path):
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(n, ast.Call) or any(k.arg == "encoding" for k in n.keywords):
            continue
        name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        if name == "fdopen" or (name == "open" and isinstance(n.func, ast.Name)):
            mode = n.args[1].value if len(n.args) > 1 and isinstance(n.args[1], ast.Constant) else "r"
            if "b" not in mode:
                yield n.lineno
        elif name in ("read_text", "write_text"):
            yield n.lineno


def test_every_text_file_names_its_encoding():
    found = [f"{p.relative_to(PKG)}:{line}" for p in sorted(PKG.rglob("*.py"))
             for line in _text_calls_without_encoding(p)]
    assert not found


@pytest.mark.parametrize("method, opts", [("pauliprop", {"min_coeff": 5e-2}), ("mps", {"max_bond": 4}),
                                          ("statevector", {})])
def test_a_result_prints_on_a_cp1252_console(method, opts):
    r = ql.simulate(ql.random_circuit(10, 12, seed=0), "Z4 Z5", method=method, device="cpu", **opts)
    f"{r!r}\n{r.explain()}\n{r.plan.explain()}\n{r.exactness.notes}".encode("cp1252")


def test_a_stored_exactness_prints_on_a_cp1252_console():
    ex_text('{"kind": "bounded", "bound": 0.1, "estimate": 0.01}').encode("cp1252")
