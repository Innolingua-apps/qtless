"""Experiment store: an append-only SQLite record of runs.

One file, `$QTLESS_HOME/store.sqlite` (default `~/.qtless`). The schema version is
SQLite's `user_version`; `MIGRATIONS[k]` takes a store from version k to k + 1, so a store
of any older version is brought up to date when it is opened, and a newer one is refused.
Circuits are stored once by content hash; run ids are uuid4 hex so stores from two machines
merge without renumbering; plan, exactness, result and versions are JSON text (their shape
grows, SQLite's JSON functions still query them); triggers make runs append-only, so
corrections are notes and reruns are linked with derived_from.
"""
from __future__ import annotations

import contextlib
import dataclasses
import json
import os
import sqlite3
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import fmt, provenance, qasm
from .ai.spend import USAGE_KEYS
from .device import get_device
from .errors import NotFound
from .pauli import PauliSum

_V1 = """
CREATE TABLE circuits (
    hash        TEXT PRIMARY KEY,            -- qasm.circuit_hash(): SHA-256 of the canonical text
    text        TEXT NOT NULL,               -- qasm.canonical()
    num_qubits  INTEGER NOT NULL,
    gate_counts TEXT NOT NULL,               -- JSON {gate: count}
    created_at  TEXT NOT NULL                -- ISO 8601 UTC
);
CREATE TABLE runs (
    id           TEXT PRIMARY KEY,           -- uuid4 hex: stores from several machines can merge
    circuit_hash TEXT NOT NULL REFERENCES circuits(hash),
    observable   TEXT,                       -- PauliSum text, NULL for shots only
    shots        INTEGER,
    params       TEXT,                       -- JSON: bound parameters and method options
    device       TEXT,
    backend      TEXT,                       -- the simulation method (Plan.method); every API and record calls it "method"
    plan         TEXT,                       -- JSON: the Plan, including reason and alternatives
    exactness    TEXT,                       -- JSON: Exactness.as_dict()
    result       TEXT,                       -- JSON: expectation, counts (or a file reference)
    timings      TEXT,                       -- JSON
    versions     TEXT,                       -- JSON: provenance
    seed         INTEGER,
    created_at   TEXT NOT NULL
);
CREATE INDEX runs_by_circuit ON runs(circuit_hash);
CREATE INDEX runs_by_time ON runs(created_at);
CREATE TRIGGER runs_no_update BEFORE UPDATE ON runs
    BEGIN SELECT RAISE(ABORT, 'runs are append-only'); END;
CREATE TRIGGER runs_no_delete BEFORE DELETE ON runs
    BEGIN SELECT RAISE(ABORT, 'runs are append-only'); END;
CREATE TABLE notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id     TEXT NOT NULL REFERENCES runs(id),
    author     TEXT NOT NULL CHECK (author IN ('human', 'ai')),
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX notes_by_run ON notes(run_id);
CREATE TABLE links (
    src        TEXT NOT NULL REFERENCES runs(id),
    dst        TEXT NOT NULL REFERENCES runs(id),
    kind       TEXT NOT NULL CHECK (kind IN ('derived_from', 'compares')),
    created_at TEXT NOT NULL,
    PRIMARY KEY (src, dst, kind)
);
"""

_V2 = """
CREATE TABLE files (                         -- large outputs, next to the database
    run_id     TEXT NOT NULL REFERENCES runs(id),
    name       TEXT NOT NULL,
    path       TEXT NOT NULL,                -- relative to the store's home
    bytes      INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, name)
);
"""

_V3 = """
CREATE TABLE tags (                          -- added after the fact, so not a column of runs
    run_id     TEXT NOT NULL REFERENCES runs(id),
    tag        TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (run_id, tag)
);
CREATE INDEX tags_by_tag ON tags(tag);
"""

_V4 = """
CREATE TABLE projects (                      -- named threads of work above runs
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL UNIQUE,
    goal       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE project_runs (                  -- membership; runs stay append-only, as with tags
    project_id INTEGER NOT NULL REFERENCES projects(id),
    run_id     TEXT NOT NULL REFERENCES runs(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, run_id)
);
CREATE TABLE project_notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    author     TEXT NOT NULL CHECK (author IN ('human', 'ai')),
    kind       TEXT NOT NULL CHECK (kind IN ('note', 'question', 'conclusion')),
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX project_notes_by_project ON project_notes(project_id);
"""

_V5 = """
CREATE TABLE problems (                      -- named observables of a project
    project_id INTEGER NOT NULL REFERENCES projects(id),
    name       TEXT NOT NULL,
    spec       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, name)
);
"""

_V6 = """
CREATE TABLE chats (                         -- conversations of the chat app
    id         TEXT PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    title      TEXT NOT NULL,
    model      TEXT NOT NULL,
    session_id TEXT,                         -- the claude CLI session the next turn resumes
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE chat_turns (                    -- one person's message and the reply to it
    chat_id        TEXT NOT NULL REFERENCES chats(id),
    turn           INTEGER NOT NULL,
    message        TEXT NOT NULL,
    session_before TEXT,                     -- resume here to branch from before this turn
    superseded_at  TEXT,                     -- set when a retry or an edit replaces the turn
    created_at     TEXT NOT NULL,
    PRIMARY KEY (chat_id, turn)
);
CREATE TABLE chat_events (                   -- what the page showed, in order (no live progress)
    chat_id    TEXT NOT NULL REFERENCES chats(id),
    turn       INTEGER NOT NULL,
    seq        INTEGER NOT NULL,
    event      TEXT NOT NULL,
    PRIMARY KEY (chat_id, turn, seq)
);
"""

_V7 = """
CREATE TABLE recipes (                       -- circuit recipes by id; canonical JSON
    id         TEXT PRIMARY KEY,
    canonical  TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE suites (                        -- frozen MaxCut instance lists
    id         TEXT PRIMARY KEY,             -- SHA-256 of the stored instances
    name       TEXT NOT NULL UNIQUE,
    spec       TEXT NOT NULL,                -- JSON: the spec the instances were generated from
    created_at TEXT NOT NULL
);
CREATE TABLE suite_instances (
    suite    TEXT NOT NULL REFERENCES suites(id),
    idx      INTEGER NOT NULL,
    n        INTEGER NOT NULL,
    edges    TEXT NOT NULL,                  -- JSON [[a, b], ...]
    weights  TEXT NOT NULL,                  -- JSON, one per edge
    optimum  REAL NOT NULL,
    split    TEXT NOT NULL CHECK (split IN ('dev', 'held_out')),
    PRIMARY KEY (suite, idx)
);
CREATE TABLE evaluations (                   -- a recipe scored on a suite split
    id          TEXT PRIMARY KEY,
    recipe      TEXT NOT NULL REFERENCES recipes(id),
    suite       TEXT NOT NULL REFERENCES suites(id),
    split       TEXT NOT NULL,
    p           INTEGER NOT NULL,
    protocol    TEXT NOT NULL,               -- JSON
    protocol_id TEXT NOT NULL,
    version     TEXT NOT NULL,
    results     TEXT NOT NULL,               -- JSON, per instance
    summary     TEXT NOT NULL,               -- JSON
    status      TEXT NOT NULL,
    seconds     REAL NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE candidates (                    -- a recipe entered in a project
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    name       TEXT NOT NULL,
    recipe     TEXT NOT NULL REFERENCES recipes(id),
    parent     INTEGER REFERENCES candidates(id),
    author     TEXT NOT NULL CHECK (author IN ('ai', 'human')),
    rationale  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (project_id, name)
);
CREATE TABLE candidate_decisions (           -- the latest one sets the candidate's status
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate  INTEGER NOT NULL REFERENCES candidates(id),
    verdict    TEXT NOT NULL CHECK (verdict IN ('keep', 'discard')),
    reason     TEXT NOT NULL,
    evidence   TEXT NOT NULL,                -- JSON list of evaluation ids
    suggested  TEXT NOT NULL,
    author     TEXT NOT NULL,
    created_at TEXT NOT NULL
);
""" + "".join(f"""
CREATE TRIGGER {t}_no_update BEFORE UPDATE ON {t}
    BEGIN SELECT RAISE(ABORT, '{t} are append-only'); END;
CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t}
    BEGIN SELECT RAISE(ABORT, '{t} are append-only'); END;
""" for t in ("recipes", "suites", "suite_instances", "evaluations", "candidates", "candidate_decisions"))

_V8 = """
DELETE FROM chat_events;                     -- chats of the claude CLI cannot be continued over the API
DELETE FROM chat_turns;
DELETE FROM chats;
ALTER TABLE chats DROP COLUMN session_id;
ALTER TABLE chat_turns DROP COLUMN session_before;
CREATE TABLE chat_messages (                 -- the conversation as the model sees it; append-only
    chat_id    TEXT NOT NULL REFERENCES chats(id),
    turn       INTEGER NOT NULL,
    seq        INTEGER NOT NULL,
    role       TEXT NOT NULL,                -- user or assistant
    content    TEXT NOT NULL,                -- JSON list of blocks, as the provider returned them
    model      TEXT,                         -- the model that wrote an assistant message
    created_at TEXT NOT NULL,
    PRIMARY KEY (chat_id, turn, seq)
);
CREATE TABLE spend (                         -- one row per model call, priced
    id                 INTEGER PRIMARY KEY,
    chat_id            TEXT,                 -- no reference: deleting a chat keeps what it cost
    turn               INTEGER,
    provider           TEXT NOT NULL,
    model              TEXT NOT NULL,
    input_tokens       INTEGER NOT NULL,
    output_tokens      INTEGER NOT NULL,
    cache_read_tokens  INTEGER NOT NULL,
    cache_write_tokens INTEGER NOT NULL,
    usd                REAL,                 -- null: no known price
    at                 TEXT NOT NULL
);
CREATE INDEX spend_at ON spend(at);
"""

_V9 = """
CREATE TABLE search_runs (                   -- autonomous search runs
    id             TEXT PRIMARY KEY,
    project_id     INTEGER NOT NULL REFERENCES projects(id),
    goal           TEXT NOT NULL,
    suite          TEXT NOT NULL,
    p              INTEGER NOT NULL,
    protocol_id    TEXT NOT NULL,
    model          TEXT NOT NULL,
    effort         TEXT NOT NULL,
    max_dollars    REAL NOT NULL,
    max_hours      REAL NOT NULL,
    max_rounds     INTEGER NOT NULL,
    stall_rounds   INTEGER NOT NULL,
    status         TEXT NOT NULL CHECK (status IN ('queued', 'running', 'stopped', 'finished', 'failed')),
    rounds         INTEGER NOT NULL DEFAULT 0,
    spend          REAL NOT NULL DEFAULT 0,
    stop_requested INTEGER NOT NULL DEFAULT 0,
    stop_reason    TEXT,
    notes          TEXT NOT NULL DEFAULT '[]', -- JSON list, one note per round
    report         TEXT,
    created_at     TEXT NOT NULL,
    started_at     TEXT,
    ended_at       TEXT
);
CREATE UNIQUE INDEX search_runs_one_active ON search_runs(project_id)  -- one queued or running run per project
    WHERE status IN ('queued', 'running');
ALTER TABLE candidates ADD COLUMN search_run TEXT REFERENCES search_runs(id);           -- the run that proposed it
ALTER TABLE candidate_decisions ADD COLUMN search_run TEXT REFERENCES search_runs(id);  -- the run that decided it
ALTER TABLE candidate_decisions ADD COLUMN reviewed_by TEXT;                -- accepted in review
ALTER TABLE candidate_decisions ADD COLUMN reviewed_at TEXT;
DROP TRIGGER candidate_decisions_no_update;  -- append-only still, apart from one review stamp
CREATE TRIGGER candidate_decisions_no_update
    BEFORE UPDATE OF id, candidate, verdict, reason, evidence, suggested, author, created_at, search_run
        ON candidate_decisions
    BEGIN SELECT RAISE(ABORT, 'candidate_decisions are append-only'); END;
CREATE TRIGGER candidate_decisions_review_once
    BEFORE UPDATE OF reviewed_by, reviewed_at ON candidate_decisions WHEN OLD.reviewed_at IS NOT NULL
    BEGIN SELECT RAISE(ABORT, 'this decision is already reviewed'); END;
"""

_V10 = """
DROP TRIGGER candidate_decisions_review_once;  -- either review column locks the stamp
CREATE TRIGGER candidate_decisions_review_once
    BEFORE UPDATE OF reviewed_by, reviewed_at ON candidate_decisions
    WHEN OLD.reviewed_at IS NOT NULL OR OLD.reviewed_by IS NOT NULL
    BEGIN SELECT RAISE(ABORT, 'this decision is already reviewed'); END;
"""

MIGRATIONS: list[str] = [_V1, _V2, _V3, _V4, _V5, _V6, _V7, _V8, _V9, _V10]  # MIGRATIONS[k]: version k -> k + 1


def _statements(script: str):
    """A migration script's statements, one at a time (a trigger's BEGIN ... END is one)."""
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip().strip(";").strip():
                yield buf
            buf = ""
    if buf.strip():
        yield buf
SCHEMA_VERSION = len(MIGRATIONS)
NOTE_KINDS = ("note", "question", "conclusion")
RUN_STATUSES = ("queued", "running", "stopped", "finished", "failed")
RUN_ENDED = ("stopped", "finished", "failed")
LARGE_COUNTS = 4096  # sample sets with more distinct outcomes go to a file


def default_home() -> Path:
    return Path(os.environ.get("QTLESS_HOME") or Path.home() / ".qtless")


class Store:
    """`retention_days` (default `$QTLESS_RETENTION_DAYS`, else keep forever) applies to
    files only: `prune()` deletes older ones, and `qtless-server` runs it once at start. Run rows
    are append-only and always kept."""

    def __init__(self, home: str | os.PathLike | None = None, retention_days: float | None = None):
        self.home = Path(home) if home is not None else default_home()
        env = os.environ.get("QTLESS_RETENTION_DAYS")
        self.retention_days = retention_days if retention_days is not None else (float(env) if env else None)
        if not self.home.exists():
            self.home.mkdir(mode=0o700, parents=True)
        self.path = self.home / "store.sqlite"
        self.conn = sqlite3.connect(self.path, isolation_level=None)  # autocommit; migrations use BEGIN
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    @property
    def version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self):
        v = self.version
        if v > SCHEMA_VERSION:
            raise RuntimeError(f"{self.path} has schema version {v}, newer than this qtless ({SCHEMA_VERSION}); "
                               "upgrade qtless")
        if v == SCHEMA_VERSION:
            return
        # Another process or thread may be opening the same new store (the web page's first
        # requests do): take the write lock, then read the version again under it.
        with self.transaction():
            for k in range(self.version, SCHEMA_VERSION):
                for stmt in _statements(MIGRATIONS[k]):
                    self.conn.execute(stmt)
                self.conn.execute(f"PRAGMA user_version = {k + 1}")

    @contextlib.contextmanager
    def transaction(self):
        """BEGIN IMMEDIATE ... COMMIT; ROLLBACK and re-raise if the body raises."""
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- runs -----------------------------------------------------------------------------
    def add_circuit(self, circ) -> str:
        h = qasm.circuit_hash(circ)
        self.conn.execute("INSERT OR IGNORE INTO circuits VALUES (?, ?, ?, ?, ?)",
                          (h, qasm.canonical(circ), circ.num_qubits, json.dumps(circ.counts(), sort_keys=True), fmt.now()))
        return h

    def circuit_text(self, circuit_hash: str) -> str:
        """The canonical OpenQASM of a stored circuit; KeyError when the hash is unknown."""
        row = self.conn.execute("SELECT text FROM circuits WHERE hash = ?", (circuit_hash,)).fetchone()
        if row is None:
            raise NotFound("circuit", circuit_hash, f"no circuit {circuit_hash}")
        return row[0]

    def add_run(self, circuit, result, *, observable=None, shots=None, params=None, device=None, seed=None,
                **options) -> str:
        """Record one simulate() call: the circuit (unbound, so symbolic parameters stay), the
        arguments it was called with, the result and its provenance. Returns the run id."""
        h = self.add_circuit(circuit)
        run_id = uuid.uuid4().hex
        result_json = {"expectation": result.expectation, "counts": result.counts, "info": result.info}
        big = result.counts is not None and len(result.counts) > LARGE_COUNTS
        if big:
            result_json["counts"], result_json["counts_file"] = None, "counts"
        if "dtype" in options:
            options["dtype"] = np.dtype(options["dtype"]).name
        dev_spec = device if device is None or isinstance(device, str) else _device_spec(device)
        obs = None if observable is None else [[c, ps] for c, ps in PauliSum.parse(observable).terms]
        versions = provenance.collect(get_device(device))
        self.conn.execute(
            "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, h, _dumps(obs), shots, _dumps({"binding": params, "options": options}), dev_spec,
             result.plan.method, _dumps(dataclasses.asdict(result.plan)), _dumps(result.exactness.as_dict()),
             _dumps(result_json),
             _dumps({"seconds": result.seconds}), _dumps(versions), seed, fmt.now()))
        if big:
            keys = sorted(result.counts)
            self.save_array(run_id, "counts", np.array([(k, result.counts[k]) for k in keys],
                                                         dtype=[("bits", f"S{len(keys[0])}"), ("count", "i8")]))
        return run_id

    def result(self, run_id: str) -> dict:
        """The stored result, with a sample set kept in a file loaded back as counts."""
        res = json.loads(self.get_run(run_id)["result"])
        if res.get("counts_file"):
            arr = self.load_array(run_id, res["counts_file"])
            res["counts"] = {b.decode(): int(c) for b, c in zip(arr["bits"], arr["count"])}
        return res

    # -- projects ---------------------------------------------------------------------------
    def create_project(self, name: str, goal: str = "") -> int:
        try:
            return self.conn.execute("INSERT INTO projects (name, goal, created_at) VALUES (?, ?, ?)",
                                     (name, goal, fmt.now())).lastrowid
        except sqlite3.IntegrityError:
            raise ValueError(f"a project named {name!r} already exists") from None

    def ensure_project(self, name: str, goal: str = "") -> bool:
        """Create the project if it is new, in one statement (two first callers cannot both create it);
        True when this call created it."""
        cur = self.conn.execute("INSERT OR IGNORE INTO projects (name, goal, created_at) VALUES (?, ?, ?)",
                                (name, goal, fmt.now()))
        return cur.rowcount == 1

    def _project_id(self, name: str) -> int:
        row = self.conn.execute("SELECT id FROM projects WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise NotFound("project", name, f"no project named {name!r}")
        return row[0]

    def add_to_project(self, name: str, run_id: str):
        pid = self._project_id(name)
        if self.conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone() is None:
            raise NotFound("run", run_id)
        self.conn.execute("INSERT OR IGNORE INTO project_runs VALUES (?, ?, ?)", (pid, run_id, fmt.now()))

    def project_note(self, name: str, text: str, kind: str = "note", author: str = "human") -> int:
        if kind not in NOTE_KINDS:
            raise ValueError(f"note kind must be one of {', '.join(NOTE_KINDS)}, got {kind!r}")
        if author not in ("human", "ai"):
            raise ValueError(f"author must be human or ai, got {author!r}")
        pid = self._project_id(name)
        return self.conn.execute(
            "INSERT INTO project_notes (project_id, author, kind, text, created_at) VALUES (?, ?, ?, ?, ?)",
            (pid, author, kind, text, fmt.now())).lastrowid

    def define_problem(self, project: str, name: str, spec: dict):
        """Store (or replace) the named problem spec of a project."""
        self.conn.execute("INSERT OR REPLACE INTO problems (project_id, name, spec, created_at) VALUES (?, ?, ?, ?)",
                          (self._project_id(project), name, json.dumps(spec), fmt.now()))

    def problems(self, project: str) -> list[dict]:
        rows = self.conn.execute("SELECT name, spec FROM problems WHERE project_id = ? ORDER BY name",
                                 (self._project_id(project),)).fetchall()
        return [{"name": n, "spec": json.loads(sp)} for n, sp in rows]

    # -- chats -----------------------------------------------------------------------
    def create_chat(self, chat_id: str, project: str, title: str, model: str):
        now = fmt.now()
        self.conn.execute("INSERT INTO chats VALUES (?, ?, ?, ?, ?, ?)",
                          (chat_id, self._project_id(project), title, model, now, now))

    def chat(self, chat_id: str) -> dict:
        row = self.conn.execute(
            "SELECT c.id, p.name, c.title, c.model, c.created_at, c.updated_at FROM chats c "
            "JOIN projects p ON p.id = c.project_id WHERE c.id = ?", (chat_id,)).fetchone()
        if row is None:
            raise NotFound("conversation", chat_id)
        return dict(zip(("id", "project", "title", "model", "created_at", "updated_at"), row))

    def chats(self) -> list[dict]:
        """Every conversation, most recently active first."""
        rows = self.conn.execute(
            "SELECT c.id, p.name, c.title, c.model, c.created_at, c.updated_at FROM chats c "
            "JOIN projects p ON p.id = c.project_id WHERE c.id NOT LIKE 'search-%' "  # search rounds
            "ORDER BY c.updated_at DESC").fetchall()
        return [dict(zip(("id", "project", "title", "model", "created_at", "updated_at"), r)) for r in rows]

    def update_chat(self, chat_id: str, **fields):
        """title and/or model; any update marks the chat active now."""
        bad = set(fields) - {"title", "model"}
        if bad:
            raise ValueError(f"cannot update {', '.join(sorted(bad))}")
        sets = "".join(f"{k} = ?, " for k in fields)
        cur = self.conn.execute(f"UPDATE chats SET {sets}updated_at = ? WHERE id = ?",
                                (*fields.values(), fmt.now(), chat_id))
        if cur.rowcount == 0:
            raise NotFound("conversation", chat_id)

    def delete_chat(self, chat_id: str):
        """The conversation and its log; its project, runs and spend rows stay."""
        self.chat(chat_id)
        with self.transaction():
            for table in ("chat_events", "chat_messages", "chat_turns", "chats"):
                self.conn.execute(f"DELETE FROM {table} WHERE {'id' if table == 'chats' else 'chat_id'} = ?",
                                  (chat_id,))

    def start_turn(self, chat_id: str, message: str) -> int:
        turn = self.conn.execute("SELECT COALESCE(MAX(turn), 0) + 1 FROM chat_turns WHERE chat_id = ?",
                                 (chat_id,)).fetchone()[0]
        self.conn.execute("INSERT INTO chat_turns VALUES (?, ?, ?, NULL, ?)",
                          (chat_id, turn, message, fmt.now()))
        self.update_chat(chat_id)
        return turn

    def add_chat_event(self, chat_id: str, turn: int, event: dict):
        self.conn.execute(
            "INSERT INTO chat_events SELECT ?, ?, COALESCE(MAX(seq), 0) + 1, ? FROM chat_events "
            "WHERE chat_id = ? AND turn = ?", (chat_id, turn, json.dumps(event), chat_id, turn))

    def add_chat_message(self, chat_id: str, turn: int, role: str, content: list, model: str | None = None):
        """Appends a message to the turn's part of the transcript; stored messages never change."""
        self.conn.execute(
            "INSERT INTO chat_messages SELECT ?, ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?, ? FROM chat_messages "
            "WHERE chat_id = ? AND turn = ?", (chat_id, turn, role, json.dumps(content), model, fmt.now(), chat_id, turn))

    def chat_messages(self, chat_id: str) -> list[dict]:
        """The transcript the next turn continues: the messages of every current turn, in order. A
        replaced turn's messages stay in the store and leave the transcript."""
        rows = self.conn.execute(
            "SELECT m.role, m.content FROM chat_messages m JOIN chat_turns t ON t.chat_id = m.chat_id "
            "AND t.turn = m.turn WHERE m.chat_id = ? AND t.superseded_at IS NULL ORDER BY m.turn, m.seq",
            (chat_id,)).fetchall()
        return [{"role": r, "content": json.loads(c)} for r, c in rows]

    def add_spend(self, chat_id: str | None, turn: int | None, provider: str, model: str, usage: dict,
                  usd: float | None = None):
        """One model call's tokens (USAGE_KEYS) and price; usd None when the price is unknown."""
        self.conn.execute(
            "INSERT INTO spend (chat_id, turn, provider, model, input_tokens, output_tokens, cache_read_tokens, "
            "cache_write_tokens, usd, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (chat_id, turn, provider, model, *(int(usage.get(k) or 0) for k in USAGE_KEYS), usd, fmt.now()))

    def spend(self, chat_id: str | None = None) -> list[dict]:
        """Spend rows, oldest first; with `chat_id`, that chat's."""
        cols = ("chat_id", "turn", "provider", "model", *USAGE_KEYS, "usd", "at")
        rows = self.conn.execute(f"SELECT {', '.join(cols)} FROM spend"
                                 + (" WHERE chat_id = ?" if chat_id else "") + " ORDER BY id",
                                 (chat_id,) if chat_id else ()).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def chat_spend(self, prefix: str) -> float:
        """Dollars of the spend rows whose chat id starts with `prefix` (a search run's rounds)."""
        esc = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return self.conn.execute("SELECT COALESCE(SUM(usd), 0) FROM spend WHERE chat_id LIKE ? ESCAPE '\\'",
                                 (esc + "%",)).fetchone()[0]

    def spend_totals(self, day_start: str, month_start: str) -> dict:
        """Dollars spent since `day_start` and since `month_start` (UTC times in the store's
        format), and how many calls since `month_start` have no known price."""
        today, month, unknown = self.conn.execute(
            "SELECT coalesce(sum(CASE WHEN at >= ? THEN usd END), 0), coalesce(sum(usd), 0), "
            "count(*) - count(usd) FROM spend WHERE at >= ?", (day_start, month_start)).fetchone()
        return {"today": today, "month": month, "unknown": unknown}

    def spend_summary(self, since: str) -> dict:
        """Spend since `since`, grouped by local day (newest first), by model and by chat (most
        spent first): calls, tokens, usd (None when no call had a price) and unknown-price calls."""
        cols = ("chat_id", "model", *USAGE_KEYS, "usd", "at")
        rows = [dict(zip(cols, r)) for r in self.conn.execute(
            f"SELECT {', '.join(cols)} FROM spend WHERE at >= ? ORDER BY id", (since,))]
        titles = dict(self.conn.execute("SELECT id, title FROM chats").fetchall())

        def group(key):
            out: dict = {}
            for r in rows:
                g = out.setdefault(key(r), {"key": key(r), "calls": 0, **dict.fromkeys(USAGE_KEYS, 0),
                                            "usd": None, "unknown": 0})
                g["calls"] += 1
                for k in USAGE_KEYS:
                    g[k] += r[k]
                if r["usd"] is None:
                    g["unknown"] += 1
                else:
                    g["usd"] = (g["usd"] or 0) + r["usd"]
            return list(out.values())

        by_spent = lambda g: (g["usd"] is None, -(g["usd"] or 0))  # noqa: E731
        local_day = lambda r: datetime.fromisoformat(r["at"]).astimezone().date().isoformat()  # noqa: E731
        by_chat = sorted(group(lambda r: r["chat_id"]), key=by_spent)
        for g in by_chat:
            g["title"] = titles.get(g["key"], "(deleted chat)")
        return {"by_day": sorted(group(local_day), key=lambda g: g["key"], reverse=True),
                "by_model": sorted(group(lambda r: r["model"]), key=by_spent),
                "by_chat": by_chat}

    def supersede_last_turn(self, chat_id: str) -> dict:
        """Marks the chat's last current turn as replaced (a retry or an edit) and returns
        it; its events stay. ValueError when the chat has no turn."""
        self.chat(chat_id)
        row = self.conn.execute(
            "SELECT turn, message FROM chat_turns WHERE chat_id = ? AND superseded_at IS NULL "
            "ORDER BY turn DESC LIMIT 1", (chat_id,)).fetchone()
        if row is None:
            raise ValueError("this conversation has no turn to replace")
        self.conn.execute("UPDATE chat_turns SET superseded_at = ? WHERE chat_id = ? AND turn = ?",
                          (fmt.now(), chat_id, row[0]))
        return {"turn": row[0], "message": row[1]}

    def chat_turns(self, chat_id: str, include_superseded: bool = False) -> list[dict]:
        """The turns in order, each with its message and events."""
        self.chat(chat_id)
        turns = self.conn.execute(
            "SELECT turn, message, superseded_at, created_at FROM chat_turns WHERE chat_id = ? "
            + ("" if include_superseded else "AND superseded_at IS NULL ") + "ORDER BY turn", (chat_id,)).fetchall()
        out = []
        for turn, message, superseded, at in turns:
            events = [json.loads(e) for (e,) in self.conn.execute(
                "SELECT event FROM chat_events WHERE chat_id = ? AND turn = ? ORDER BY seq", (chat_id, turn))]
            out.append({"turn": turn, "message": message, "superseded_at": superseded, "created_at": at,
                        "events": events})
        return out

    def projects(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT p.name, p.goal, p.created_at, COUNT(r.run_id) FROM projects p "
            "LEFT JOIN project_runs r ON r.project_id = p.id GROUP BY p.id ORDER BY p.id").fetchall()
        return [{"name": n, "goal": g, "created_at": at, "runs": k} for n, g, at, k in rows]

    def project(self, name: str) -> dict:
        """The project's goal, run ids (in the order added), notes, and open questions: questions
        with no conclusion after them."""
        row = self.conn.execute("SELECT id, goal, created_at FROM projects WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise NotFound("project", name, f"no project named {name!r}")
        pid, goal, at = row
        runs = [r for (r,) in self.conn.execute(
            "SELECT run_id FROM project_runs WHERE project_id = ? ORDER BY rowid", (pid,))]
        notes = [{"id": i, "author": a, "kind": k, "text": t, "created_at": c} for i, a, k, t, c in self.conn.execute(
            "SELECT id, author, kind, text, created_at FROM project_notes WHERE project_id = ? ORDER BY id", (pid,))]
        last = max((n["id"] for n in notes if n["kind"] == "conclusion"), default=0)
        return {"name": name, "goal": goal, "created_at": at, "runs": runs, "notes": notes,
                "open_questions": [n for n in notes if n["kind"] == "question" and n["id"] > last]}

    # -- tags, notes, queries ---------------------------------------------------------------
    def tag(self, run_id: str, *tags: str):
        for t in tags:
            self.conn.execute("INSERT OR IGNORE INTO tags VALUES (?, ?, ?)", (run_id, t, fmt.now()))

    def add_note(self, run_id: str, text: str, author: str = "human") -> int:
        cur = self.conn.execute("INSERT INTO notes (run_id, author, text, created_at) VALUES (?, ?, ?, ?)",
                                (run_id, author, text, fmt.now()))
        return cur.lastrowid

    def link(self, src: str, dst: str, kind: str = "derived_from"):
        """Record that run `src` was derived from (or compares with) run `dst`."""
        if kind not in ("derived_from", "compares"):
            raise ValueError(f"link kind must be derived_from or compares, got {kind!r}")
        if kind == "derived_from" and (src == dst or src in self._ancestors(dst)):
            raise ValueError(f"linking {src} to {dst} would make a derived_from cycle")
        self.conn.execute("INSERT OR IGNORE INTO links VALUES (?, ?, ?, ?)", (src, dst, kind, fmt.now()))

    def _ancestors(self, run_id: str) -> set[str]:
        seen, todo = set(), [run_id]
        while todo:
            for (parent,) in self.conn.execute(
                    "SELECT dst FROM links WHERE src = ? AND kind = 'derived_from'", (todo.pop(),)):
                if parent not in seen:
                    seen.add(parent)
                    todo.append(parent)
        return seen

    def chain(self, run_id: str) -> list[dict]:
        """The research thread through a run: its derived_from ancestors (following the
        earliest parent), the run, then everything derived from it, in time order. Each row is
        a runs() summary plus its notes."""
        up, node = [], run_id
        while True:
            row = self.conn.execute(
                "SELECT l.dst FROM links l JOIN runs r ON r.id = l.dst WHERE l.src = ? AND l.kind = 'derived_from' "
                "ORDER BY r.created_at, r.rowid LIMIT 1", (node,)).fetchone()
            if row is None:
                break
            node = row[0]
            up.append(node)
        down, todo = set(), [run_id]
        while todo:
            for (child,) in self.conn.execute(
                    "SELECT src FROM links WHERE dst = ? AND kind = 'derived_from'", (todo.pop(),)):
                if child not in down:
                    down.add(child)
                    todo.append(child)
        rows = [self.runs(run_id=i)[0] for i in reversed(up)] + [self.runs(run_id=run_id)[0]]
        rows += sorted((self.runs(run_id=i)[0] for i in down), key=lambda r: r["created_at"])
        for r in rows:
            r["notes"] = [{"author": au, "text": t, "created_at": at} for au, t, at in self.conn.execute(
                "SELECT author, text, created_at FROM notes WHERE run_id = ? ORDER BY id", (r["id"],))]
        return rows

    def chain_text(self, run_id: str) -> str:
        """chain() as readable lines: one block per run, its notes indented."""
        lines = []
        for i, r in enumerate(self.chain(run_id), 1):
            val = "" if r["expectation"] is None else f" <O>={r['expectation']:.6g}"
            lines.append(f"{i}. {r['created_at'][:19]} {r['id'][:8]} {r['method']}{val} ({r['kind']})")
            lines += [f"     [{n['author']}] {n['text']}" for n in r["notes"]]
        return "\n".join(lines)

    def runs(self, *, run_id: str | None = None, circuit=None, method: str | None = None, tag: str | None = None,
             since: str | None = None, until: str | None = None, note: str | None = None,
             limit: int | None = None) -> list[dict]:
        """Runs matching every given filter, oldest first, as summary rows. `circuit` is a
        Circuit or its hash; `since`/`until` are ISO times (inclusive); `note` is a substring
        of any of the run's notes."""
        where, args = [], []
        if run_id is not None:
            where.append("r.id = ?"), args.append(run_id)
        if circuit is not None:
            where.append("r.circuit_hash = ?"), args.append(circuit if isinstance(circuit, str)
                                                           else qasm.circuit_hash(circuit))
        if method is not None:
            where.append("r.backend = ?"), args.append(method)
        if tag is not None:
            where.append("r.id IN (SELECT run_id FROM tags WHERE tag = ?)"), args.append(tag)
        if since is not None:
            where.append("r.created_at >= ?"), args.append(since)
        if until is not None:
            where.append("r.created_at <= ?"), args.append(until)
        if note is not None:
            where.append("r.id IN (SELECT run_id FROM notes WHERE instr(text, ?) > 0)"), args.append(note)
        sql = ("SELECT r.id, r.created_at, r.circuit_hash, r.observable, r.shots, r.backend, r.device, r.seed, "
               "r.exactness, r.result FROM runs r" + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY r.created_at, r.rowid" + (f" LIMIT {int(limit)}" if limit else ""))
        out = []
        for rid, at, h, obs, shots, backend, device, seed, ex, res in self.conn.execute(sql, args).fetchall():
            ex, res = json.loads(ex), json.loads(res)
            tags = [t for (t,) in self.conn.execute("SELECT tag FROM tags WHERE run_id = ? ORDER BY tag", (rid,))]
            out.append({"id": rid, "created_at": at, "circuit_hash": h, "observable": fmt.obs_text(obs),
                        "shots": shots, "method": backend, "device": device, "seed": seed,
                        "expectation": res.get("expectation"), "kind": ex["kind"], "bound": ex["bound"],
                        "estimate": ex["estimate"], "tags": tags})
        return out

    def compare(self, a: str, b: str) -> list[tuple[str, object, object]]:
        """Rows (field, value in a, value in b) for two runs: what they ran, how, and what came out.
        Method options appear only where the two differ."""
        ra, rb = self.get_run(a), self.get_run(b)
        pa, pb = json.loads(ra["params"]), json.loads(rb["params"])
        xa, xb = json.loads(ra["result"]), json.loads(rb["result"])
        va, vb = json.loads(ra["versions"]), json.loads(rb["versions"])
        rows = [("run", a, b), ("created", ra["created_at"], rb["created_at"]),
                ("circuit", ra["circuit_hash"][:12], rb["circuit_hash"][:12]),
                ("observable", fmt.obs_text(ra["observable"]), fmt.obs_text(rb["observable"])),
                ("shots", ra["shots"], rb["shots"]), ("params", pa["binding"], pb["binding"]),
                ("method", ra["backend"], rb["backend"]), ("device", ra["device"], rb["device"])]
        oa, ob = pa["options"], pb["options"]
        rows += [(k, oa.get(k), ob.get(k)) for k in sorted((set(oa) | set(ob)) - {"method"})
                 if oa.get(k) != ob.get(k)]
        rows += [("expectation", xa.get("expectation"), xb.get("expectation"))]
        if xa.get("expectation") is not None and xb.get("expectation") is not None:
            rows.append(("difference", "", xb["expectation"] - xa["expectation"]))
        rows += [("exactness", fmt.ex_text(ra["exactness"]), fmt.ex_text(rb["exactness"])),
                 ("seconds", json.loads(ra["timings"])["seconds"], json.loads(rb["timings"])["seconds"]),
                 ("qtless", f"{va['qtless']} {(va['git_commit'] or '')[:7]}", f"{vb['qtless']} {(vb['git_commit'] or '')[:7]}")]
        return rows

    def compare_table(self, a: str, b: str) -> str:
        """compare() as an aligned text table."""
        def cell(v):
            return f"{v:.6g}" if isinstance(v, float) else ("" if v is None else str(v))

        rows = [("", "a", "b")] + [(f, cell(x), cell(y)) for f, x, y in self.compare(a, b)]
        w = [max(len(r[i]) for r in rows) for i in range(3)]
        return "\n".join(f"{f:<{w[0]}}  {x:<{w[1]}}  {y}".rstrip() for f, x, y in rows)

    # -- files ----------------------------------------------------------------------------
    def save_array(self, run_id: str, name: str, array) -> Path:
        """Write `array` as `files/<run_id>/<name>.npy` (memory-mappable) and register it."""
        if not self.conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone():
            raise sqlite3.IntegrityError(f"no run {run_id!r}")
        rel = Path("files") / run_id / f"{name}.npy"
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, np.asarray(array), allow_pickle=False)
        self.conn.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?, ?)",
                          (run_id, name, str(rel), path.stat().st_size, fmt.now()))
        return path

    def load_array(self, run_id: str, name: str, mmap: bool = False):
        row = self.conn.execute("SELECT path FROM files WHERE run_id = ? AND name = ?", (run_id, name)).fetchone()
        if row is None:
            raise FileNotFoundError(f"run {run_id} has no file {name!r} (never saved, or removed by retention)")
        return np.load(self.home / row[0], mmap_mode="r" if mmap else None, allow_pickle=False)

    def files(self, run_id: str) -> list[dict]:
        cur = self.conn.execute("SELECT name, path, bytes, created_at FROM files WHERE run_id = ? ORDER BY name",
                                (run_id,))
        return [dict(zip(("name", "path", "bytes", "created_at"), r)) for r in cur]

    def prune(self, now: float | None = None) -> int:
        """Delete files older than `retention_days`; returns how many. Runs stay."""
        if self.retention_days is None:
            return 0
        cutoff = datetime.fromtimestamp((now or time.time()) - self.retention_days * 86400, timezone.utc)
        old = self.conn.execute("SELECT run_id, name, path FROM files WHERE created_at < ?",
                                (cutoff.isoformat(timespec="microseconds"),)).fetchall()
        for run_id, name, rel in old:
            (self.home / rel).unlink(missing_ok=True)
            self.conn.execute("DELETE FROM files WHERE run_id = ? AND name = ?", (run_id, name))
        return len(old)

    def get_run(self, run_id: str) -> dict:
        cur = self.conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,))
        row = cur.fetchone()
        if row is None:
            raise NotFound("run", run_id)
        return dict(zip([d[0] for d in cur.description], row))

    def rerun(self, run_id: str):
        """Execute a stored run again from its record alone."""
        from .api import simulate  # the simulation stack, for rerun alone; the store is imported everywhere
        rec = self.get_run(run_id)
        text = self.conn.execute("SELECT text FROM circuits WHERE hash = ?", (rec["circuit_hash"],)).fetchone()[0]
        args = json.loads(rec["params"])
        options = dict(args["options"])
        if "dtype" in options:
            options["dtype"] = np.dtype(options["dtype"])
        return simulate(qasm.parse(text), PauliSum.from_json(rec["observable"]), shots=rec["shots"],
                        params=args["binding"], device=rec["device"], seed=rec["seed"], **options)

    # -- suites -------------------------------------------------------------------
    def add_suite(self, suite_id: str, name: str, spec: dict, instances: list[dict]):
        """Freeze a suite: its spec and every instance, in one transaction."""
        try:
            with self.transaction():
                self.conn.execute("INSERT INTO suites VALUES (?, ?, ?, ?)",
                                  (suite_id, name, json.dumps(spec, sort_keys=True), fmt.now()))
                self.conn.executemany(
                    "INSERT INTO suite_instances VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(suite_id, x["idx"], x["n"], json.dumps(x["edges"]), json.dumps(x["weights"]), x["optimum"],
                      x["split"]) for x in instances])
        except sqlite3.IntegrityError:
            raise ValueError(f"a suite named {name!r} already exists") from None

    def suite(self, name: str) -> dict | None:
        """The suite with its instances, or None."""
        row = self.conn.execute("SELECT id, name, spec, created_at FROM suites WHERE name = ?", (name,)).fetchone()
        if row is None:
            return None
        sid, name, spec, at = row
        rows = self.conn.execute("SELECT idx, n, edges, weights, optimum, split FROM suite_instances "
                                 "WHERE suite = ? ORDER BY idx", (sid,)).fetchall()
        return {"id": sid, "name": name, "spec": json.loads(spec), "created_at": at,
                "instances": [{"idx": i, "n": n, "edges": json.loads(e), "weights": json.loads(w), "optimum": o,
                               "split": sp} for i, n, e, w, o, sp in rows]}

    def suites(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT s.name, s.id, s.created_at, COUNT(i.idx), SUM(i.split = 'held_out') FROM suites s "
            "LEFT JOIN suite_instances i ON i.suite = s.id GROUP BY s.id ORDER BY s.created_at").fetchall()
        return [{"name": n, "id": sid, "created_at": at, "instances": k, "held_out": h or 0}
                for n, sid, at, k, h in rows]

    # -- recipes and evaluations --------------------------------------------------
    def add_recipe(self, recipe_id: str, canonical: str):
        self.conn.execute("INSERT OR IGNORE INTO recipes VALUES (?, ?, ?)", (recipe_id, canonical, fmt.now()))

    def add_evaluation(self, e: dict):
        """One evaluation row; a resumed or recomputed evaluation is a new row (append-only)."""
        self.conn.execute(
            "INSERT INTO evaluations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (e["id"], e["recipe"], e["suite"], e["split"], e["p"], json.dumps(e["protocol"], sort_keys=True),
             e["protocol_id"], e["version"], json.dumps(e["results"]), json.dumps(e["summary"]), e["status"],
             e["seconds"], e["created_at"]))

    _EVAL = ("SELECT id, recipe, suite, split, p, protocol, protocol_id, version, results, summary, status, "
             "seconds, created_at FROM evaluations ")

    @staticmethod
    def _evaluation(row) -> dict | None:
        if row is None:
            return None
        keys = ("id", "recipe", "suite", "split", "p", "protocol", "protocol_id", "version", "results", "summary",
                "status", "seconds", "created_at")
        e = dict(zip(keys, row))
        for k in ("protocol", "results", "summary"):
            e[k] = json.loads(e[k])
        return e

    def evaluation(self, evaluation_id: str) -> dict | None:
        return self._evaluation(self.conn.execute(self._EVAL + "WHERE id = ?", (evaluation_id,)).fetchone())

    def latest_evaluation(self, recipe: str, suite: str, split: str, p: int, protocol_id: str,
                          version: str) -> dict | None:
        """The newest evaluation with this key, complete or stopped."""
        return self._evaluation(self.conn.execute(
            self._EVAL + "WHERE recipe = ? AND suite = ? AND split = ? AND p = ? AND protocol_id = ? AND version = ? "
            "ORDER BY rowid DESC LIMIT 1", (recipe, suite, split, p, protocol_id, version)).fetchone())

    def complete_evaluations(self, recipe: str, suite: str | None = None, split: str | None = None,
                             p: int | None = None, protocol_id: str | None = None) -> list[dict]:
        """Complete evaluations of a recipe, newest first, optionally in one setting (any version)."""
        where, args = ["recipe = ?", "status = 'complete'"], [recipe]
        for col, v in (("suite", suite), ("split", split), ("p", p), ("protocol_id", protocol_id)):
            if v is not None:
                where.append(f"{col} = ?")
                args.append(v)
        rows = self.conn.execute(self._EVAL + "WHERE " + " AND ".join(where) + " ORDER BY rowid DESC", args)
        return [self._evaluation(r) for r in rows.fetchall()]

    def add_candidate(self, project: str, name: str, recipe: str, parent: int | None, author: str,
                      rationale: str, search_run: str | None = None) -> int:
        try:
            return self.conn.execute(
                "INSERT INTO candidates (project_id, name, recipe, parent, author, rationale, created_at, search_run) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (self._project_id(project), name, recipe, parent, author, rationale, fmt.now(), search_run)).lastrowid
        except sqlite3.IntegrityError as e:
            if "UNIQUE" not in str(e):
                raise NotFound("search run", search_run) from None
            raise ValueError(f"a candidate named {name!r} already exists in {project!r}") from None

    def candidates(self, project: str) -> list[dict]:
        """The project's candidates in the order they were added, with canonical recipe and decisions."""
        rows = self.conn.execute(
            "SELECT c.id, c.name, c.recipe, r.canonical, c.parent, c.author, c.rationale, c.created_at, c.search_run "
            "FROM candidates c JOIN recipes r ON r.id = c.recipe WHERE c.project_id = ? ORDER BY c.id",
            (self._project_id(project),)).fetchall()
        out = []
        for cid, name, rid, canon, parent, author, rationale, at, search_run in rows:
            ds = self.conn.execute("SELECT id, verdict, reason, evidence, suggested, author, created_at, search_run, "
                                   "reviewed_by, reviewed_at FROM candidate_decisions WHERE candidate = ? ORDER BY id",
                                   (cid,)).fetchall()
            out.append({"id": cid, "name": name, "recipe": rid, "canonical": json.loads(canon), "parent_id": parent,
                        "author": author, "rationale": rationale, "created_at": at, "search_run": search_run,
                        "decisions": [{"id": did, "verdict": v, "reason": r, "evidence": json.loads(e),
                                       "suggested": json.loads(sg), "author": a, "created_at": t, "search_run": sr,
                                       "reviewed_by": rb, "reviewed_at": ra}
                                      for did, v, r, e, sg, a, t, sr, rb, ra in ds]})
        return out

    def add_decision(self, candidate: int, verdict: str, reason: str, evidence: list[str], suggested: dict,
                     author: str, search_run: str | None = None) -> int:
        return self.conn.execute(
            "INSERT INTO candidate_decisions (candidate, verdict, reason, evidence, suggested, author, created_at, "
            "search_run) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (candidate, verdict, reason, json.dumps(evidence), json.dumps(suggested), author, fmt.now(),
             search_run)).lastrowid

    def review_decision(self, decision_id: int, by: str) -> dict:
        """Stamp a decision as reviewed (accepted); a decision is reviewed once."""
        if not isinstance(by, str) or not by.strip():
            raise ValueError("a review needs a non-empty `by`")
        if self.conn.execute("SELECT 1 FROM candidate_decisions WHERE id = ?", (decision_id,)).fetchone() is None:
            raise NotFound("decision", decision_id)
        try:
            row = self.conn.execute("UPDATE candidate_decisions SET reviewed_by = ?, reviewed_at = ? WHERE id = ? "
                                    "RETURNING reviewed_by, reviewed_at", (by, fmt.now(), decision_id)).fetchone()
        except sqlite3.IntegrityError as e:
            raise ValueError(f"decision {decision_id} is already reviewed") from e
        return {"id": decision_id, "reviewed_by": row[0], "reviewed_at": row[1]}

    def decision(self, decision_id: int) -> dict:
        """One decision: its candidate's id, verdict, evidence, author, run and review stamp."""
        row = self.conn.execute("SELECT id, candidate, verdict, reason, evidence, author, search_run, reviewed_by, "
                                "reviewed_at FROM candidate_decisions WHERE id = ?", (decision_id,)).fetchone()
        if row is None:
            raise NotFound("decision", decision_id)
        d = dict(zip(("id", "candidate", "verdict", "reason", "evidence", "author", "search_run", "reviewed_by",
                      "reviewed_at"), row))
        d["evidence"] = json.loads(d["evidence"])
        return d

    def overturn_decision(self, decision_id: int, *, verdict: str, reason: str, suggested: dict, by: str,
                          reviewed_by: str | None = None) -> int:
        """Append `by`'s decision on the same candidate (same evidence and run) and stamp this one
        reviewed (by `reviewed_by`, else `by`), both or neither; the new decision's id. Refused once
        this one is reviewed."""
        d = self.decision(decision_id)
        with self.transaction():
            new = self.add_decision(d["candidate"], verdict, reason, d["evidence"], suggested, by,
                                    search_run=d["search_run"])
            self.review_decision(decision_id, reviewed_by or by)
        return new

    def to_review(self, run_id: str) -> int:
        """How many of the run's agent decisions are not reviewed yet (a superseded one no longer counts)."""
        return self.conn.execute("SELECT COUNT(*) FROM candidate_decisions d WHERE d.search_run = ? AND d.author = 'ai' "
                                 "AND d.reviewed_at IS NULL AND d.id = (SELECT MAX(id) FROM candidate_decisions "
                                 "WHERE candidate = d.candidate)", (run_id,)).fetchone()[0]


    # -- search runs --------------------------------------------------------------
    _RUN_COLS = ("id", "project", "goal", "suite", "p", "protocol_id", "model", "effort", "max_dollars", "max_hours",
                 "max_rounds", "stall_rounds", "status", "rounds", "spend", "stop_requested", "stop_reason", "notes",
                 "report", "created_at", "started_at", "ended_at")
    _RUN = ("SELECT r.id, p.name, r.goal, r.suite, r.p, r.protocol_id, r.model, r.effort, r.max_dollars, r.max_hours, "
            "r.max_rounds, r.stall_rounds, r.status, r.rounds, r.spend, r.stop_requested, r.stop_reason, r.notes, "
            "r.report, r.created_at, r.started_at, r.ended_at FROM search_runs r JOIN projects p ON p.id = r.project_id ")
    _RUN_FIELDS = ("status", "rounds", "spend", "stop_reason", "report", "stop_requested")

    def _run(self, row) -> dict:
        r = dict(zip(self._RUN_COLS, row))
        r["notes"] = json.loads(r["notes"])
        r["stop_requested"] = bool(r["stop_requested"])
        return r

    def add_search_run(self, project: str, *, goal: str, suite: str, p: int, protocol_id: str, model: str,
                       effort: str, max_dollars: float, max_hours: float, max_rounds: int, stall_rounds: int) -> str:
        """A new queued run; refused while the project has a queued or running one."""
        pid = self._project_id(project)
        rid = uuid.uuid4().hex[:12]
        try:
            self.conn.execute(
                "INSERT INTO search_runs (id, project_id, goal, suite, p, protocol_id, model, effort, max_dollars, "
                "max_hours, max_rounds, stall_rounds, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)",
                (rid, pid, goal, suite, p, protocol_id, model, effort, max_dollars, max_hours, max_rounds,
                 stall_rounds, fmt.now()))
        except sqlite3.IntegrityError:
            row = self.conn.execute("SELECT id, status FROM search_runs WHERE project_id = ? "
                                    "AND status IN ('queued', 'running')", (pid,)).fetchone()
            if row is None:
                raise
            raise ValueError(f"project {project!r} already has a {row[1]} search run {row[0]}") from None
        return rid

    def claim_search_run(self, run_id: str | None = None) -> dict | None:
        """Move a queued run (the oldest when no id is given) to running; None if there is none to claim."""
        pick = "?" if run_id is not None else \
            "(SELECT id FROM search_runs WHERE status = 'queued' ORDER BY created_at, rowid LIMIT 1)"
        row = self.conn.execute(f"UPDATE search_runs SET status = 'running', started_at = ? "
                                f"WHERE id = {pick} AND status = 'queued' RETURNING id",
                                (fmt.now(), run_id) if run_id is not None else (fmt.now(),)).fetchone()
        return None if row is None else self.search_run(row[0])

    def update_search_run(self, run_id: str, **fields):
        """Fields among status, rounds, spend, stop_reason, report, stop_requested. An ended run
        (stopped, finished, failed) keeps its status; moving to one of those sets ended_at."""
        bad = set(fields) - set(self._RUN_FIELDS)
        if bad:
            raise ValueError(f"cannot update {', '.join(sorted(bad))} of a search run")
        current = self.search_run(run_id)["status"]
        if not fields:
            return
        sets, args = [f"{k} = ?" for k in fields], list(fields.values())
        where, wargs = "id = ?", [run_id]
        if "status" in fields:
            new = fields["status"]
            if new not in RUN_STATUSES:
                raise ValueError(f"status must be one of {', '.join(RUN_STATUSES)}, got {new!r}")
            if current in RUN_ENDED:
                raise ValueError(f"search run {run_id} is {current}; its status cannot change")
            if new == "queued":
                raise ValueError(f"search run {run_id} is {current}; only a new run is queued")
            if new == "running":
                raise ValueError(f"search run {run_id} is {current}; a run starts only by claim_search_run")
            if new in RUN_ENDED:
                sets.append("ended_at = ?")
                args.append(fmt.now())
            where, wargs = "id = ? AND status = ?", [run_id, current]
        if "stop_requested" in fields:
            args[list(fields).index("stop_requested")] = int(bool(fields["stop_requested"]))
        cur = self.conn.execute(f"UPDATE search_runs SET {', '.join(sets)} WHERE {where}", (*args, *wargs))
        if cur.rowcount == 0:
            raise ValueError(f"search run {run_id} changed status meanwhile; read it again")

    def stop_queued_run(self, run_id: str, reason: str, report: str) -> bool:
        """End a run that is still queued as stopped; False when it is not queued (a claim may have won)."""
        return self.conn.execute("UPDATE search_runs SET status = 'stopped', stop_reason = ?, report = ?, ended_at = ? "
                                 "WHERE id = ? AND status = 'queued' RETURNING id",
                                 (reason, report, fmt.now(), run_id)).fetchone() is not None

    def add_round_note(self, run_id: str, note: str | dict) -> int:
        """Append a round note (text, or an object); returns how many notes the run now holds."""
        value, arg = ("json(?)", json.dumps(note)) if isinstance(note, dict) else ("?", note)
        row = self.conn.execute(f"UPDATE search_runs SET notes = json_insert(notes, '$[#]', {value}) WHERE id = ? "
                                "RETURNING json_array_length(notes)", (arg, run_id)).fetchone()
        if row is None:
            raise NotFound("search run", run_id)
        return row[0]

    def search_run(self, run_id: str) -> dict:
        row = self.conn.execute(self._RUN + "WHERE r.id = ?", (run_id,)).fetchone()
        if row is None:
            raise NotFound("search run", run_id)
        return self._run(row)

    def search_runs(self, project: str | None = None) -> list[dict]:
        """Runs, newest first; one project's when named."""
        where, args = ("WHERE r.project_id = ? ", (self._project_id(project),)) if project is not None else ("", ())
        rows = self.conn.execute(self._RUN + where + "ORDER BY r.created_at DESC, r.rowid DESC", args).fetchall()
        return [self._run(r) for r in rows]

def _device_spec(d) -> str:
    """The get_device() spec that gives this device back: its profile name, else gpu or cpu."""
    if getattr(d, "budget_source", "") == "profile":
        return d.name.removesuffix(" (budget)")
    return "gpu" if d.is_gpu else "cpu"



def _plain(x):
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, np.ndarray):
        return x.tolist()
    return str(x)


def _dumps(x) -> str | None:
    return None if x is None else json.dumps(x, default=_plain, sort_keys=True)
