"""qtless notebooks as nbformat 4.5 files.

fixtures/nbformat.v4.5.schema.json is nbformat's own schema (github.com/jupyter/nbformat,
nbformat/v4/nbformat.v4.5.schema.json, BSD-3-Clause), checked with jsonschema when installed.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from qtless import notebook as nbf
from qtless import qasm

SCHEMA = Path(__file__).parent / "fixtures" / "nbformat.v4.5.schema.json"

QAOA = """OPENQASM 2.0;
include "qelib1.inc";
qreg q[3];
h q;
rzz(2*gamma) q[0], q[1];
rzz(2*gamma) q[1], q[2];
rx(2*beta) q;
"""


def every_kind():
    circ = nbf.circuit_cell(QAOA, {"gamma": 0.4, "beta": 0.3})
    return nbf.new_notebook([
        nbf.markdown_cell("# QAOA on a path\nThe cost is $\\sum_{ij} Z_i Z_j$, π/4 ✓."),
        circ,
        nbf.run_cell(observable="Z0*Z1 + Z1*Z2", shots=None, circuit=circ["id"]),
        nbf.sweep_cell(observable="Z0*Z1 + Z1*Z2", param="gamma", start=0, stop=1.5, points=16),
    ], project="maxcut")


def validate(text):
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.validate(json.loads(text), json.loads(SCHEMA.read_text()))


def test_every_cell_kind_round_trips_byte_for_byte():
    text = nbf.dumps(every_kind())
    nb = nbf.loads(text)
    assert [nbf.kind(c) for c in nb["cells"]] == ["markdown", "circuit", "run", "sweep"]
    assert nb["cells"][1]["source"] == QAOA
    assert nb["cells"][1]["metadata"]["qtless"]["params"] == {"gamma": 0.4, "beta": 0.3}
    assert nb["metadata"]["qtless"] == {"version": 1, "project": "maxcut"}
    assert nbf.dumps(nb) == text
    validate(text)
    assert set(qasm.parse(nb["cells"][1]["source"]).parameters) == {"gamma", "beta"}


def test_file_shape_follows_jupyter():
    text = nbf.dumps(every_kind())
    raw = json.loads(text)
    assert text.endswith("}\n") and text.startswith('{\n "cells": [')
    assert raw["nbformat"] == 4 and raw["nbformat_minor"] == 5
    md, circ, run, sweep = raw["cells"]
    assert md["cell_type"] == "markdown" and circ["cell_type"] == run["cell_type"] == "raw"
    assert circ["source"][0] == "OPENQASM 2.0;\n" and circ["source"][-1] == "rx(2*beta) q;\n"
    assert run["source"] == ["run <Z0*Z1 + Z1*Z2> on circuit " + circ["id"] + "; method auto"]
    assert sweep["source"] == ["sweep <Z0*Z1 + Z1*Z2> over gamma from 0 to 1.5 in 16 points on circuit above"]


def test_summaries_are_regenerated_on_write():
    nb = every_kind()
    nb["cells"][2]["metadata"]["qtless"]["shots"] = 1000
    nb["cells"][2]["source"] = "stale text"
    out = nbf.loads(nbf.dumps(nb))
    assert out["cells"][2]["source"].startswith("run <Z0*Z1 + Z1*Z2>, 1000 shots")


def test_reads_plain_jupyter_files():
    """Older files and foreign cells: ids are added, sources joined, unknown cells kept."""
    old = {"nbformat": 4, "nbformat_minor": 2, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"}},
           "cells": [{"cell_type": "code", "metadata": {}, "source": ["x = 1\n", "x"], "outputs": [],
                      "execution_count": None},
                     {"cell_type": "raw", "metadata": {}, "source": "plain"}]}
    nb = nbf.loads(json.dumps(old))
    assert nb["nbformat_minor"] == 5 and all(c["id"] for c in nb["cells"])
    assert [nbf.kind(c) for c in nb["cells"]] == ["other", "other"]
    assert nb["cells"][0]["source"] == "x = 1\nx"
    assert nb["metadata"]["kernelspec"]["name"] == "python3"
    validate(nbf.dumps(nb))


@pytest.mark.parametrize("text,msg", [
    ("not json", "not JSON"),
    ('{"nbformat": 3, "cells": []}', "nbformat 4"),
    ('{"nbformat": 4, "cells": [{"source": "x"}]}', "cell_type"),
])
def test_bad_files(text, msg):
    with pytest.raises(nbf.NotebookError, match=msg):
        nbf.loads(text)


def test_duplicate_ids_are_replaced():
    nb = nbf.new_notebook([nbf.markdown_cell("a", id="x"), nbf.markdown_cell("b", id="x")])
    ids = [c["id"] for c in nbf.loads(nbf.dumps(nb))["cells"]]
    assert ids[0] == "x" and ids[1] != "x"


def test_lines_split_at_newlines_only():
    """The IDE splits sources at "\\n" only; so must the file writer, or the bytes differ."""
    text = "a\u2028b\rc\x0cd\ne"
    out = json.loads(nbf.dumps(nbf.new_notebook([nbf.markdown_cell(text)])))
    assert out["cells"][0]["source"] == ["a\u2028b\rc\x0cd\n", "e"]


# The IDE writes notebooks in JavaScript, byte for byte like json.dumps(indent=1, sort_keys=True,
# ensure_ascii=False): floats must come out as repr(float) does (exponent form below 1e-4 and from
# 1e16, two-digit exponents). Integral floats are the one thing JSON cannot tell apart (0.0 reads
# back as 0), so none are in the sample.
JS_WRITER = Path(__file__).resolve().parents[1] / "qtless" / "web" / "shared" / "pyjson.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_ide_writer_formats_numbers_like_json_dumps():
    model = {"y": [2.9802322387695312e-08, 1e-05, 0.0001, 0.00012345, 1.5, 3, 2000, 1.5e16, 123456789012345678.0,
                   -0.5, -1e-7, 1e21, 1e300, 1e-300, 5e-324, 0.1 + 0.2], "s": "café \"q\"", "e": {}, "l": [], "n": None}
    expect = json.dumps(model, indent=1, sort_keys=True, ensure_ascii=False)
    js = f"import {{ stringify }} from '{JS_WRITER.as_uri()}'; process.stdout.write(stringify(JSON.parse(process.argv[1])))"
    cmd = ["node", "--input-type=module", "-e", js, "--", json.dumps(model)]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
    assert out == expect
