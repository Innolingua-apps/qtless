"""OpenQASM round trips, observable parsing and the web API handlers."""
import math

import numpy as np
import pytest

import qtless as ql
from qtless import examples, qasm, server
from qtless.pauli import PauliSum
from qtless.web_routes import sim


def test_qasm_roundtrip_and_broadcast():
    src = """OPENQASM 2.0; include "qelib1.inc";
    qreg a[2]; qreg b[3]; creg c[5];
    h a;                       // broadcast over the register
    cx a[0], b[1]; rz(pi/2) b[0];
    rzz(2*gamma + 0.1) a[1],b[2];
    u(0.1, -pi, pi/4) b[2]; cnot a[1], b;
    measure a -> c; barrier a;"""
    c = qasm.parse(src)
    assert c.num_qubits == 5 and c.parameters == ["gamma"]
    assert [op.name for op in c.ops][:2] == ["h", "h"]
    assert c.ops[-3:] == [ql.circuit.Op("cx", (1, q), ()) for q in (2, 3, 4)]
    assert qasm.parse(qasm.dumps(c)).ops == c.ops


@pytest.mark.parametrize("src,msg", [
    ("qreg q[2]; h q[2];", "out of range"),
    ("qreg q[2]; foo q[0];", "unknown gate"),
    ("qreg q[2]; rz(a*b) q[0];", "not linear"),
    ("h q[0];", "no qreg"),
    ("qreg q[2]; cx q[0];", "acts on 2"),
    ("qreg q[2];\n\nrx(1/0) q[0];", "line 3"),
])
def test_qasm_errors(src, msg):
    with pytest.raises(qasm.QasmError, match=msg):
        qasm.parse(src)


def test_qasm_matches_builder():
    c1 = qasm.parse("qreg q[3]; h q[0]; cx q[0],q[1]; ry(0.3) q[2]; cp(pi/4) q[2],q[0];")
    c2 = ql.Circuit(3)
    c2.h(0); c2.cx(0, 1); c2.ry(0.3, 2); c2.cp(math.pi / 4, 2, 0)
    assert c1.ops == c2.ops


@pytest.mark.parametrize("text,terms", [
    ("Z0 Z1", [(1.0, {0: "Z", 1: "Z"})]),
    ("0.5*Z0 Z1 + X2 - 0.25 Y3", [(0.5, {0: "Z", 1: "Z"}), (1.0, {2: "X"}), (-0.25, {3: "Y"})]),
    ("ZZI", [(1.0, {0: "Z", 1: "Z"})]),
    ("-Z3", [(-1.0, {3: "Z"})]),
    ("1e-3*Z0 - 2.5e+1 X1", [(1e-3, {0: "Z"}), (-25.0, {1: "X"})]),
])
def test_observable_text(text, terms):
    assert PauliSum.parse(text).terms == terms


def test_every_example_builds_and_plans():
    for e in examples.listing():
        r = examples.build(e["id"])
        c = qasm.parse(r["qasm"])
        out = sim.api_plan({"qasm": r["qasm"], "observable": r["observable"], "shots": r["shots"], "device": "gb10"})
        assert out["plan"]["method"] in {"stabilizer", "statevector", "lightcone", "mps", "pauliprop"}
        assert c.num_qubits >= 2


def test_api_run_and_sweep():
    r = sim.api_run({"qasm": "qreg q[2]; h q[0]; cx q[0],q[1];", "observable": "Z0 Z1", "shots": 200, "seed": 1})
    assert r["expectation"] == pytest.approx(1.0)
    assert {b for b, _ in r["counts"]} <= {"00", "11"} and r["shots"] == 200
    ex = examples.build("qaoa", {"qubits": 6})
    s = sim.api_sweep({"qasm": ex["qasm"], "observable": ex["observable"], "param": "gamma",
                          "start": 0, "stop": 1, "points": 5, "params": {"beta": 0.3}})
    c = qasm.parse(ex["qasm"])
    loop = [ql.simulate(c, ex["observable"], params={"gamma": g, "beta": 0.3}, dtype=np.complex128).expectation
            for g in np.linspace(0, 1, 5)]
    assert np.allclose(s["y"], loop, atol=1e-5)


def test_api_errors_are_clean():
    with pytest.raises(server.ApiError, match="line 1"):
        sim.api_parse({"qasm": "qreg q[1]; h q[3];"})
    with pytest.raises(server.ApiError, match="qubit 5"):
        sim.api_plan({"qasm": "qreg q[2]; h q[0];", "observable": "Z5"})
    with pytest.raises(server.ApiError, match="observable, shots"):
        sim.api_plan({"qasm": "qreg q[2]; h q[0];"})


def test_huge_clifford_plan_formats_memory():
    ex = examples.build("ghz", {"qubits": 3000})
    p = sim.api_plan({"qasm": ex["qasm"], "observable": ex["observable"]})["plan"]
    assert p["method"] == "stabilizer" and "2^" in " ".join(p["alternatives"])


def test_vendored_libraries_are_served_with_their_types():
    """KaTeX and highlight.js are served locally, so the AI pane renders offline."""
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        page = urllib.request.urlopen(base + "/ide.html", timeout=10).read().decode()
        for path in ("vendor/katex/katex.min.js", "vendor/katex/katex.min.css", "vendor/highlight/highlight.min.js"):
            assert path in page
            assert urllib.request.urlopen(f"{base}/{path}", timeout=10).status == 200
        font = urllib.request.urlopen(base + "/vendor/katex/fonts/KaTeX_Main-Regular.woff2", timeout=10)
        assert font.headers["Content-Type"] == "font/woff2"
        for lic in ("katex", "highlight"):
            assert (server.WEB / "vendor" / lic / "LICENSE").is_file()
    finally:
        srv.shutdown()


def test_the_ide_is_the_main_page_and_the_classic_one_is_gone():
    """`/` serves the IDE, `/ide` still works, `/classic` and the standalone `chat.html` are retired."""
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    get = lambda p: urllib.request.urlopen(base + p, timeout=10).read().decode()  # noqa: E731
    try:
        ide = (server.WEB / "ide.html").read_text()
        assert get("/") == ide and get("/ide") == ide
        for gone in ("/classic", "/chat.html"):  # the AI pane is the chat
            with pytest.raises(urllib.error.HTTPError) as e:
                get(gone)
            assert e.value.code == 404
        assert not (server.WEB / "index.html").exists() and not (server.WEB / "app.js").exists()
        assert not (server.WEB / "chat.html").exists()
    finally:
        srv.shutdown()


def test_pages_load_es_modules_and_every_import_resolves():
    """ide/main.js is an ES module over web/ide/*.js, chat.js (the AI pane's dynamic import) and
    web/shared/*.js: each import is served as JS."""
    import posixpath
    import re
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        html = urllib.request.urlopen(f"{base}/ide.html", timeout=10).read().decode()
        assert '<script type="module" src="ide/main.js">' in html
        seen = set()
        todo = ["ide/main.js"]
        while todo:
            path = todo.pop()
            if path in seen:
                continue
            seen.add(path)
            r = urllib.request.urlopen(f"{base}/{path}", timeout=10)
            assert r.headers["Content-Type"].startswith("text/javascript")
            src = r.read().decode()
            for imp in re.findall(r'^import .* from "(\.\.?/[^"]+)";', src, re.M) + re.findall(r'import\("(\.\.?/[^"]+)"\)', src):
                todo.append(posixpath.normpath(posixpath.join(posixpath.dirname(path), imp)))
        for mod in ("chat", "ide/ai-pane", "shared/api", "shared/cards", "shared/dom", "shared/markdown", "shared/plot"):
            assert f"{mod}.js" in seen
    finally:
        srv.shutdown()


def test_parse_gives_each_op_its_source_line():
    src = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[3];\n\nh q;  // broadcast: three ops on line 5\ncx q[0], q[1]; rz(pi/4) q[2];\n'
    ops = sim.api_parse({"qasm": src})["ops"]
    assert [(o["name"], o["line"]) for o in ops] == [("h", 5), ("h", 5), ("h", 5), ("cx", 6), ("rz", 6)]
    lines = []
    qasm.parse(src, lines=lines)
    assert lines == [5, 5, 5, 6, 6]


def test_the_plan_preview_routes_noise_as_the_run_does():
    bell = "qreg q[2]; h q[0]; cx q[0], q[1];"
    assert sim.api_plan({"qasm": bell, "shots": 10, "depolarizing": 0.01})["plan"]["method"] == "trajectories"
    assert sim.api_plan({"qasm": bell, "observable": "Z0 Z1", "depolarizing": 0.01})["plan"]["method"] == "pauliprop"
