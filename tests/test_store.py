"""Experiment store schema and migrations."""
import sqlite3

import pytest

from qtless import store
from qtless.store import Store


def _columns(conn, table):
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def test_fresh_store_has_the_schema(tmp_path):
    s = store.Store(tmp_path)
    assert s.path == tmp_path / "store.sqlite" and s.path.exists()
    assert s.version == store.SCHEMA_VERSION
    c = s.conn
    assert _columns(c, "circuits") == ["hash", "text", "num_qubits", "gate_counts", "created_at"]
    assert _columns(c, "runs") == ["id", "circuit_hash", "observable", "shots", "params", "device", "backend",
                                   "plan", "exactness", "result", "timings", "versions", "seed", "created_at"]
    assert _columns(c, "notes") == ["id", "run_id", "author", "text", "created_at"]
    assert _columns(c, "links") == ["src", "dst", "kind", "created_at"]
    assert c.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_home_defaults_to_qtless_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path / "h"))
    assert store.Store().path == tmp_path / "h" / "store.sqlite"
    monkeypatch.delenv("QTLESS_HOME")
    assert store.default_home().name == ".qtless"


def test_reopening_is_idempotent(tmp_path):
    store.Store(tmp_path).close()
    s = store.Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION


def _insert_run(c, run_id="r1"):
    c.execute("INSERT OR IGNORE INTO circuits VALUES ('h', 'qreg q[1];', 1, '{}', '2026-10-09')")
    c.execute("INSERT INTO runs (id, circuit_hash, created_at) VALUES (?, 'h', '2026-10-09')", (run_id,))


def test_constraints(tmp_path):
    c = store.Store(tmp_path).conn
    _insert_run(c)
    with pytest.raises(sqlite3.IntegrityError):  # unknown circuit
        c.execute("INSERT INTO runs (id, circuit_hash, created_at) VALUES ('r2', 'nope', 'x')")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO notes (run_id, author, text, created_at) VALUES ('r1', 'bot', 'hi', 'x')")
    c.execute("INSERT INTO notes (run_id, author, text, created_at) VALUES ('r1', 'ai', 'hi', 'x')")
    _insert_run(c, "r2")
    c.execute("INSERT INTO links VALUES ('r2', 'r1', 'derived_from', 'x')")
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("INSERT INTO links VALUES ('r2', 'r1', 'likes', 'x')")


def test_runs_are_append_only(tmp_path):
    c = store.Store(tmp_path).conn
    _insert_run(c)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        c.execute("UPDATE runs SET seed = 1 WHERE id = 'r1'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        c.execute("DELETE FROM runs WHERE id = 'r1'")


def test_migrations_run_in_order_from_version_1(tmp_path, monkeypatch):
    latest = store.SCHEMA_VERSION
    with monkeypatch.context() as m:  # a store written by the version-1 code
        m.setattr(store, "SCHEMA_VERSION", 1)
        assert store.Store(tmp_path).version == 1
    assert store.Store(tmp_path).version == latest  # upgraded in place
    nxt = "ALTER TABLE runs ADD COLUMN tag TEXT"
    monkeypatch.setattr(store, "MIGRATIONS", store.MIGRATIONS + [nxt])
    monkeypatch.setattr(store, "SCHEMA_VERSION", latest + 1)
    s = store.Store(tmp_path)
    assert s.version == latest + 1 and "tag" in _columns(s.conn, "runs")


def test_newer_store_is_refused(tmp_path):
    s = store.Store(tmp_path)
    s.conn.execute("PRAGMA user_version = 99")
    s.close()
    with pytest.raises(RuntimeError, match="newer"):
        store.Store(tmp_path)


# -- provenance and re-execution ------------------------------------------------------
import json  # noqa: E402

import numpy as np  # noqa: E402

import qtless as ql  # noqa: E402
from qtless import provenance  # noqa: E402
from qtless.circuit import Param  # noqa: E402


@pytest.mark.slow
def test_provenance_fields():
    p = provenance.collect(ql.get_device("cpu"))
    assert p["qtless"] == ql.__version__
    assert len(p["git_commit"]) == 40 and isinstance(p["git_dirty"], bool)
    assert len(p["uv_lock_sha256"]) == 64
    assert p["device"]["name"] and p["device"]["memory_bytes"] > 0
    assert p["python"] and p["numpy"] == np.__version__
    gpu = provenance.collect(ql.get_device("gpu"))
    if gpu["device"]["is_gpu"]:
        assert gpu["cuda_runtime"] and gpu["cuda_driver"] and gpu["cupy"]



def test_provenance_without_a_checkout_uses_the_build_record(monkeypatch):
    monkeypatch.setattr(provenance, "_git", lambda *a: None)
    monkeypatch.delenv("QTLESS_GIT_COMMIT", raising=False)
    p = provenance.collect(ql.get_device("cpu"))
    assert p["git_commit"] is None and p["git_dirty"] is None
    monkeypatch.setenv("QTLESS_GIT_COMMIT", "a" * 40)
    monkeypatch.setenv("QTLESS_GIT_DIRTY", "0")
    p = provenance.collect(ql.get_device("cpu"))
    assert p["git_commit"] == "a" * 40 and p["git_dirty"] is False


def _runs():
    sym = ql.Circuit(3).h(0).cx(0, 1).rx(Param("t", 2.0, 0.25), 2).rzz(Param("g"), 1, 2)
    yield ql.random_circuit(6, 4, seed=3), dict(observable="Z0 Z1 + 0.5*X2", method="statevector")
    yield ql.random_circuit(6, 4, seed=4), dict(shots=500, seed=11, method="statevector")
    yield ql.random_circuit(10, 6, seed=5), dict(observable="Z4", method="pauliprop", min_coeff=1e-2)
    yield sym, dict(observable="Z2", params={"t": 0.3, "g": -1.1})
    yield ql.Circuit(2).h(0).cx(0, 1), dict(observable="Z0", method="trajectories", amplitude_damping=0.1,
                                             trajectories=30, seed=5)


def test_stored_runs_re_execute_to_the_same_result(tmp_path):
    s = store.Store(tmp_path)
    for circ, opts in _runs():
        r = ql.simulate(circ, device="cpu", **opts)
        run_id = s.add_run(circ, r, device="cpu", **opts)
        rec = s.get_run(run_id)
        assert rec["circuit_hash"] == ql.qasm.circuit_hash(circ)
        assert rec["backend"] == r.plan.method and rec["seed"] == opts.get("seed")
        assert json.loads(rec["versions"])["qtless"] == ql.__version__
        again = s.rerun(run_id)
        assert again.plan.method == r.plan.method
        assert again.expectation == r.expectation and again.counts == r.counts
        assert again.exactness.as_dict() == r.exactness.as_dict()
    assert s.conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 5


def test_circuits_are_stored_once(tmp_path):
    s = store.Store(tmp_path)
    c = ql.random_circuit(4, 2, seed=0)
    for obs in ("Z0", "Z1"):
        s.add_run(c, ql.simulate(c, obs, device="cpu"), observable=obs, device="cpu")
    assert s.conn.execute("SELECT count(*) FROM circuits").fetchone()[0] == 1


# -- recording from simulate() and the web API ---------------------------------------
from qtless.web_routes import sim  # noqa: E402


def test_record_off_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    r = ql.simulate(ql.random_circuit(4, 2, seed=0), "Z0", device="cpu")
    assert r.run_id is None and not (tmp_path / "store.sqlite").exists()


def test_record_on_stores_a_reproducible_run(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    c = ql.Circuit(3).h(0).cx(0, 1).rx(Param("t"), 2)
    r = ql.simulate(c, "Z2", shots=300, params={"t": 0.4}, device="cpu", record=True)  # no seed given
    assert r.run_id and r.counts
    s = store.Store()
    rec = s.get_run(r.run_id)
    assert rec["seed"] is not None  # chosen and recorded, so the sample set is reproducible
    again = s.rerun(r.run_id)
    assert again.counts == r.counts and again.expectation == r.expectation


def test_record_into_a_given_store_and_device_objects(tmp_path):
    s = store.Store(tmp_path)
    r = ql.simulate(ql.random_circuit(4, 2, seed=1), "X1", device=ql.get_device("cpu"), record=s)
    assert s.get_run(r.run_id)["device"] == "cpu"
    assert s.rerun(r.run_id).expectation == r.expectation


def test_a_failing_store_never_loses_the_result(tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x")
    monkeypatch.setenv("QTLESS_HOME", str(blocker))
    with pytest.warns(RuntimeWarning, match="not recorded"):
        r = ql.simulate(ql.random_circuit(4, 2, seed=0), "Z0", device="cpu", record=True)
    assert r.expectation is not None and r.run_id is None and r.info["record_error"]

    def boom(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(store.Store, "add_run", boom)
    with pytest.warns(RuntimeWarning, match="disk I/O"):
        r = ql.simulate(ql.random_circuit(4, 2, seed=0), "Z0", device="cpu", record=store.Store(tmp_path / "s"))
    assert r.expectation is not None and r.run_id is None


def test_web_api_records_on_request(tmp_path, monkeypatch):
    monkeypatch.setenv("QTLESS_HOME", str(tmp_path))
    body = {"qasm": "qreg q[2]; h q[0]; cx q[0],q[1];", "observable": "Z0 Z1", "device": "cpu"}
    assert sim.api_run(body).get("run_id") is None
    out = sim.api_run({**body, "record": True})
    assert out["run_id"] and store.Store().get_run(out["run_id"])["backend"] == out["plan"]["method"]


# -- large outputs as files ------------------------------------------------------------
import os  # noqa: E402
import time  # noqa: E402


def _a_run(s):
    c = ql.random_circuit(4, 2, seed=0)
    return s.add_run(c, ql.simulate(c, "Z0", device="cpu"), observable="Z0", device="cpu")


def test_store_migrates_to_v2_with_a_files_table(tmp_path):
    s = store.Store(tmp_path)
    assert s.version == store.SCHEMA_VERSION >= 2
    assert _columns(s.conn, "files") == ["run_id", "name", "path", "bytes", "created_at"]


def test_arrays_round_trip_through_files(tmp_path):
    s = store.Store(tmp_path)
    run_id = _a_run(s)
    a = (np.arange(1 << 12) * (1 + 2j)).astype(np.complex64)
    s.save_array(run_id, "state", a)
    assert [f["name"] for f in s.files(run_id)] == ["state"]
    assert s.files(run_id)[0]["bytes"] >= a.nbytes
    np.testing.assert_array_equal(s.load_array(run_id, "state"), a)
    assert isinstance(s.load_array(run_id, "state", mmap=True), np.memmap)
    with pytest.raises(sqlite3.IntegrityError):
        s.save_array("no-such-run", "state", a)


def test_large_sample_sets_go_to_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "LARGE_COUNTS", 10)
    s = store.Store(tmp_path)
    c = ql.random_circuit(8, 4, seed=2)
    r = ql.simulate(c, shots=4000, seed=1, device="cpu")
    assert len(r.counts) > 10
    run_id = s.add_run(c, r, shots=4000, seed=1, device="cpu")
    stored = json.loads(s.get_run(run_id)["result"])
    assert stored["counts"] is None and stored["counts_file"] == "counts"
    assert s.result(run_id)["counts"] == r.counts
    small = s.add_run(c, ql.simulate(c, shots=5, seed=1, device="cpu"), shots=5, seed=1, device="cpu")
    assert json.loads(s.get_run(small)["result"])["counts"]


def test_retention_prunes_old_files_but_keeps_runs(tmp_path):
    s = store.Store(tmp_path, retention_days=1)
    run_id = _a_run(s)
    s.save_array(run_id, "state", np.zeros(8))
    assert s.prune() == 0  # fresh files are kept
    old = time.time() + 2 * 86400
    assert s.prune(now=old) == 1
    assert s.files(run_id) == [] and s.get_run(run_id)
    with pytest.raises(FileNotFoundError, match="retention"):
        s.load_array(run_id, "state")
    assert store.Store(tmp_path).retention_days is None
    os.environ["QTLESS_RETENTION_DAYS"] = "30"
    try:
        assert store.Store(tmp_path).retention_days == 30
    finally:
        del os.environ["QTLESS_RETENTION_DAYS"]


@pytest.mark.slow
def test_a_28_qubit_state_saved_and_reloaded(tmp_path):
    n = 28
    sv = ql.StateVector(n, ql.get_device(), dtype=np.complex64)
    for q in (0, 9, 27):
        sv.apply_matrix(np.array([[1, 1], [1, -1]]) / np.sqrt(2), (q,))
    psi = sv.statevector()
    del sv
    s = store.Store(tmp_path)
    run_id = _a_run(s)
    s.save_array(run_id, "state", psi)
    back = s.load_array(run_id, "state", mmap=True)
    assert back.shape == (1 << n,) and back.dtype == np.complex64
    np.testing.assert_array_equal(back, psi)


# -- query and compare ----------------------------------------------------------------
def _three_runs(s):
    c = ql.random_circuit(5, 3, seed=9)
    a = ql.simulate(c, "Z0 Z1", method="statevector", device="cpu", record=s)
    b = ql.simulate(c, "Z0 Z1", method="pauliprop", min_coeff=1e-2, device="cpu", record=s)
    other = ql.random_circuit(5, 3, seed=10)
    o = ql.simulate(other, "Z2", device="cpu", record=s)
    return c, a.run_id, b.run_id, o.run_id


def test_query_by_id_circuit_and_method(tmp_path):
    s = store.Store(tmp_path)
    c, a, b, o = _three_runs(s)
    assert [r["id"] for r in s.runs()] == [a, b, o]  # oldest first
    assert [r["id"] for r in s.runs(run_id=b)] == [b]
    assert [r["id"] for r in s.runs(circuit=c)] == [a, b]  # a Circuit or its hash
    assert [r["id"] for r in s.runs(circuit=ql.qasm.circuit_hash(c))] == [a, b]
    assert [r["id"] for r in s.runs(method="pauliprop")] == [b]
    row = s.runs(run_id=a)[0]
    assert row["observable"] == "Z0 Z1" and row["kind"] == "exact" and row["expectation"] is not None
    assert [r["id"] for r in s.runs(limit=1)] == [a]


def test_query_by_tag_time_and_note_text(tmp_path):
    s = store.Store(tmp_path)
    _, a, b, o = _three_runs(s)
    s.tag(a, "baseline", "qaoa")
    s.tag(b, "qaoa")
    assert [r["id"] for r in s.runs(tag="qaoa")] == [a, b]
    assert s.runs(run_id=a)[0]["tags"] == ["baseline", "qaoa"]
    t_b = s.get_run(b)["created_at"]
    assert [r["id"] for r in s.runs(since=t_b)] == [b, o]
    assert [r["id"] for r in s.runs(until=t_b)] == [a, b]
    s.add_note(o, "landscape too flat at p=2", author="ai")
    assert [r["id"] for r in s.runs(note="too flat")] == [o]
    assert s.runs(note="nothing like this") == []


def test_compare_two_runs_as_a_table(tmp_path):
    s = store.Store(tmp_path)
    _, a, b, _ = _three_runs(s)
    rows = s.compare(a, b)
    fields = {f: (x, y) for f, x, y in rows}
    assert fields["circuit"][0] == fields["circuit"][1]
    assert fields["method"] == ("statevector", "pauliprop")
    assert fields["exactness"][0] == "exact" and fields["exactness"][1].startswith("bounded")
    assert "min_coeff" in fields
    text = s.compare_table(a, b)
    assert "method" in text and "statevector" in text and "pauliprop" in text
    assert "difference" in text


# -- notes and iteration chains --------------------------------------------------------
def _qaoa_thread(s):
    from qtless.examples import qaoa

    ids = []
    for p in (1, 2, 3):
        c = qaoa(6, p)
        r = ql.simulate(c, "Z0 Z1", params={k: 0.4 for k in c.parameters}, device="cpu", record=s)
        ids.append(r.run_id)
    return ids


def test_a_chain_of_three_runs_lists_in_order_with_notes(tmp_path):
    s = store.Store(tmp_path)
    a, b, c = _qaoa_thread(s)
    s.add_note(a, "p=1 baseline", author="human")
    s.link(b, a)  # b derived_from a
    s.add_note(b, "tried p=2, landscape too flat", author="ai")
    s.link(c, b)
    s.add_note(c, "moved to p=3", author="ai")
    s.add_note(c, "looks better; check with shots", author="human")
    for start in (a, b, c):  # walkable from any run in the thread
        chain = s.chain(start)
        assert [r["id"] for r in chain] == [a, b, c]
    notes = [[(n["author"], n["text"]) for n in r["notes"]] for r in s.chain(c)]
    assert notes == [[("human", "p=1 baseline")], [("ai", "tried p=2, landscape too flat")],
                     [("ai", "moved to p=3"), ("human", "looks better; check with shots")]]
    text = s.chain_text(c)
    assert text.index("p=1 baseline") < text.index("too flat") < text.index("moved to p=3")


def test_compares_links_are_not_part_of_the_chain_and_cycles_are_refused(tmp_path):
    s = store.Store(tmp_path)
    a, b, c = _qaoa_thread(s)
    s.link(b, a)
    s.link(c, a, kind="compares")
    assert [r["id"] for r in s.chain(b)] == [a, b]
    assert [r["id"] for r in s.chain(c)] == [c]
    with pytest.raises(ValueError, match="cycle"):
        s.link(a, b)
    with pytest.raises(ValueError, match="kind"):
        s.link(c, b, kind="likes")


def test_store_is_a_context_manager(tmp_path):
    with Store(tmp_path) as s:
        assert s.version >= 1
    with pytest.raises(sqlite3.ProgrammingError):
        s.conn.execute("SELECT 1")


def test_transaction_commits_and_rolls_back(tmp_path):
    with Store(tmp_path) as s:
        with s.transaction():
            s.conn.execute("INSERT INTO suites VALUES ('a', 'n1', '{}', 't')")
        assert s.conn.execute("SELECT count(*) FROM suites").fetchone()[0] == 1
        with pytest.raises(RuntimeError):
            with s.transaction():
                s.conn.execute("INSERT INTO suites VALUES ('b', 'n2', '{}', 't')")
                raise RuntimeError("boom")
        assert s.conn.execute("SELECT count(*) FROM suites").fetchone()[0] == 1
        assert not s.conn.in_transaction
