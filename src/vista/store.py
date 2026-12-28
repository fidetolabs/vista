"""The store: what Vista was told, kept after the agent that told it has gone.

The claim this module exists to keep: **a new run adds to the record, it never
clears it.** The author's words, 2026-12-28: *"i do not want it to be reset for
whenever agent work. again and again."* So every write here is an append, the
only thing that empties anything is :meth:`Store.reset_all` and its named
siblings, and a tool a new run does not mention keeps the state it had along
with when it was last heard from.

Three things are kept, not one (acceptance A16):

1. the **status** of servers, their tools and the runs that called them;
2. each widget's **last result**, so a finished widget comes back finished;
3. the **layout** itself, so the screen he left is the screen he returns to.

Two rules this file is answerable for, both easy to break and invisible when
broken:

* **It stores what it was told, as told.** ``reported_at`` is the emitter's own
  clock, copied through untouched, and is ``NULL`` when the emitter gave none --
  never a helpful substitute. Vista's own receipt clock lives in a separate
  column that says so: ``received_at``. A reader can always tell which is whose.
* **Idle is a row.** A declared server and a declared tool are stored with no
  calls at all, because the idle screen has to be able to name what it is
  waiting for. ``idle`` is therefore the *absence of any call* against a known
  tool, which is exactly what :mod:`vista.agentrun` already means by it -- the
  store writes no fake status event to say so.

Nothing here opens a stream, drives an adapter or serves a page. It takes the
records :func:`vista.agentrun.read_line` already produces, and answers the whole
board in one read with no agent running.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from vista.agentrun import (
    FAILED,
    FINISHED,
    IDLE,
    RUNNING,
    Call,
    Declaration,
    RunState,
    ToolState,
)

#: Bumped when the tables below change shape. Written once, read on open, so an
#: older Vista meeting a newer file says so instead of guessing.
SCHEMA_VERSION = 1

#: The watcher's override, before the XDG default is consulted.
PATH_ENV = "VISTA_STORE"

#: What a blob is for. The status has tables of its own; these two are the
#: keyed blobs of A16 -- a widget's last result, and the layout.
RESULT = "result"
LAYOUT = "layout"

#: The name a layout is stored under when the caller does not choose one.
CURRENT = "current"

SCHEMA = """
CREATE TABLE IF NOT EXISTS vista_store (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- A run is Vista's own bookkeeping handle for one agent run. It carries no
-- emitter figure: only who it was, and when Vista first heard from it.
CREATE TABLE IF NOT EXISTS runs (
    run         TEXT PRIMARY KEY,
    source      TEXT,
    label       TEXT,
    received_at TEXT NOT NULL
);

-- Declared servers. A row here with no calls anywhere is the idle board.
CREATE TABLE IF NOT EXISTS servers (
    server          TEXT PRIMARY KEY,
    phase           TEXT,
    declared        INTEGER NOT NULL DEFAULT 0,
    first_seen_run  TEXT,
    received_at     TEXT NOT NULL
);

-- Declared tools, likewise: known and never called is a ROW, not an absence.
CREATE TABLE IF NOT EXISTS tools (
    server          TEXT NOT NULL,
    tool            TEXT NOT NULL,
    declared        INTEGER NOT NULL DEFAULT 0,
    first_seen_run  TEXT,
    received_at     TEXT NOT NULL,
    PRIMARY KEY (server, tool)
);

-- Every status Vista was told, one row per report, append only. Keyed by
-- server, tool and run, so two runs of the same tool are two records rather
-- than one overwritten one -- and so is each report within a run.
CREATE TABLE IF NOT EXISTS status_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run         TEXT NOT NULL,
    server      TEXT NOT NULL,
    tool        TEXT NOT NULL,
    call_order  INTEGER NOT NULL,
    status      TEXT NOT NULL,
    reported_at TEXT,            -- the EMITTER'S clock, as given. NULL if none.
    progress    REAL,
    error       TEXT,
    ref         TEXT,
    source      TEXT,            -- where the row came from: the stream's name
    received_at TEXT NOT NULL    -- VISTA'S receipt clock. Never confused above.
);

CREATE INDEX IF NOT EXISTS status_events_tool
    ON status_events (server, tool, id);
CREATE INDEX IF NOT EXISTS status_events_run
    ON status_events (run, id);

-- A widget's last result and the layout: the same keyed blob store, kept apart
-- by `kind`. The body is the caller's JSON, handed back exactly as given.
CREATE TABLE IF NOT EXISTS blobs (
    kind        TEXT NOT NULL,
    key         TEXT NOT NULL,
    body        TEXT NOT NULL,
    reported_at TEXT,
    source      TEXT,
    run         TEXT,
    revision    INTEGER NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (kind, key)
);

-- Every revision ever written, append only, so a result is not lost by being
-- replaced. Only a reset removes anything from either table.
CREATE TABLE IF NOT EXISTS blob_revisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    key         TEXT NOT NULL,
    body        TEXT NOT NULL,
    reported_at TEXT,
    source      TEXT,
    run         TEXT,
    revision    INTEGER NOT NULL,
    received_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS blob_revisions_key ON blob_revisions (kind, key, id);
"""


class StoreError(RuntimeError):
    """The store cannot be used as asked -- refused here, not deeper in."""


def default_path() -> Path:
    """Where the file lives when the watcher has not said.

    Never inside the repository: an XDG-style data directory under the user's
    home, so a checkout can be deleted without taking the record with it.
    ``$VISTA_STORE`` overrides it; ``$XDG_DATA_HOME`` moves the directory.
    """
    chosen = os.environ.get(PATH_ENV)
    if chosen:
        return Path(chosen).expanduser()
    base = os.environ.get("XDG_DATA_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".local" / "share"
    return root / "vista" / "vista.sqlite3"


def _utc_now() -> str:
    """Vista's own receipt clock. Only ever written to ``received_at``."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    """Vista's record of what it was told, in one SQLite file.

    ``path`` defaults to :func:`default_path`; ``":memory:"`` is honoured for
    tests. A missing file is created, parents and all -- a fresh machine has no
    store and Vista still starts, with an empty store reading as an idle board
    rather than an error.
    """

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        now: Callable[[], str] = _utc_now,
    ) -> None:
        self.path = ":memory:" if str(path) == ":memory:" else Path(
            path if path is not None else default_path()
        ).expanduser()
        self._now = now
        if isinstance(self.path, Path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        # **One store, several threads.** The page is served on the event
        # loop, the producer pulls each step on a worker thread, and both read
        # and write this file; Python's sqlite3 is built serialized, so the
        # connection is shared with a lock around every transaction rather than
        # reopened per thread. The lock is what keeps two writers from
        # interleaving one BEGIN with the other's COMMIT.
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._prepare()

    # ------------------------------------------------------------- lifecycle

    def _prepare(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(SCHEMA)
            row = self._conn.execute(
                "SELECT value FROM vista_store WHERE key = 'schema_version'"
            ).fetchone()
            if row is None:
                self._conn.execute(
                    "INSERT INTO vista_store (key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            elif int(row["value"]) > SCHEMA_VERSION:
                raise StoreError(
                    f"this store was written by a newer Vista "
                    f"(schema {row['value']}, this one reads {SCHEMA_VERSION})"
                )

    @property
    def schema_version(self) -> int:
        row = self._conn.execute(
            "SELECT value FROM vista_store WHERE key = 'schema_version'"
        ).fetchone()
        return int(row["value"])

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ runs

    def start_run(self, *, source: str | None = None, label: str | None = None,
                  run: str | None = None) -> str:
        """Register one run and hand back its id. Appends; clears nothing.

        The id is Vista's own handle, not a figure from the emitter, which is
        why it is generated here and recorded with a receipt time only.
        """
        run = run or uuid.uuid4().hex
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR IGNORE INTO runs (run, source, label, received_at) "
                "VALUES (?, ?, ?, ?)",
                (run, source, label, self._now()),
            )
        return run

    def runs(self) -> list[dict[str, Any]]:
        """Every run known, oldest first, with how many statuses it reported."""
        rows = self._conn.execute(
            "SELECT r.run, r.source, r.label, r.received_at, "
            "       (SELECT COUNT(*) FROM status_events e WHERE e.run = r.run) AS reports "
            "FROM runs r ORDER BY r.received_at, r.rowid"
        ).fetchall()
        return [dict(row) for row in rows]

    # ----------------------------------------------------------- the writing

    def record_declaration(
        self,
        declaration: Declaration,
        *,
        run: str,
        received_at: str | None = None,
    ) -> None:
        """A server and its tools, known with no calls at all.

        **Delete this and the idle screen has nothing to name.** A declaration
        never rewinds a status: it writes no status event, it only puts the
        server and its tools on the board. A tool already known keeps its row
        and gains ``declared``.
        """
        at = received_at or self._now()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO servers (server, phase, declared, first_seen_run, received_at) "
                "VALUES (?, ?, 1, ?, ?) "
                "ON CONFLICT(server) DO UPDATE SET "
                "  declared = 1, "
                "  phase = COALESCE(excluded.phase, servers.phase), "
                "  received_at = excluded.received_at",
                (declaration.server, declaration.phase, run, at),
            )
            for name in declaration.tools:
                self._conn.execute(
                    "INSERT INTO tools (server, tool, declared, first_seen_run, received_at) "
                    "VALUES (?, ?, 1, ?, ?) "
                    "ON CONFLICT(server, tool) DO UPDATE SET declared = 1",
                    (declaration.server, name, run, at),
                )

    def record_call(
        self,
        call: Call,
        *,
        run: str,
        source: str | None = None,
        received_at: str | None = None,
    ) -> int:
        """One reported status, appended. Returns the new event's id.

        Every field below is the emitter's, copied through: ``status``,
        ``progress``, ``error``, ``ref`` and ``reported_at`` (its ``at``). An
        absent number is stored as ``NULL``; the store derives nothing and
        invents no timestamp. Vista's receipt time goes in ``received_at``, a
        column that says whose clock it is.
        """
        at = received_at or self._now()
        with self._lock, self._conn:
            # Called without being declared is still KNOWN -- by having
            # happened. Refusing it would hide real work.
            self._conn.execute(
                "INSERT OR IGNORE INTO servers "
                "(server, phase, declared, first_seen_run, received_at) "
                "VALUES (?, NULL, 0, ?, ?)",
                (call.server, run, at),
            )
            self._conn.execute(
                "INSERT OR IGNORE INTO tools "
                "(server, tool, declared, first_seen_run, received_at) "
                "VALUES (?, ?, 0, ?, ?)",
                (call.server, call.tool, run, at),
            )
            cursor = self._conn.execute(
                "INSERT INTO status_events "
                "(run, server, tool, call_order, status, reported_at, progress, "
                " error, ref, source, received_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run, call.server, call.tool, call.order, call.status, call.at,
                 call.progress, call.error, call.ref, source, at),
            )
        return int(cursor.lastrowid or 0)

    def knows_call(self, call: Call, *, run: str) -> bool:
        """Is this exact report already in the record, under this run?

        **For a source that re-reads a record it does not own.** Qanat's
        execution log is Qanat's, and Vista reads the whole of it again on
        every start; without this, one execution would be appended once per
        restart and the log would show it three times on Thursday. Every field
        is compared, so a second report of the same call that says something
        new -- a status, a time, a reason -- is still appended.
        """
        row = self._conn.execute(
            "SELECT 1 FROM status_events WHERE run = ? AND server = ? AND tool = ? "
            "AND call_order = ? AND status = ? "
            "AND reported_at IS ? AND progress IS ? AND error IS ? AND ref IS ? "
            "LIMIT 1",
            (run, call.server, call.tool, call.order, call.status,
             call.at, call.progress, call.error, call.ref),
        ).fetchone()
        return row is not None

    def record(
        self,
        record: Declaration | Call,
        *,
        run: str,
        source: str | None = None,
        received_at: str | None = None,
    ) -> None:
        """Whichever of the two line shapes :mod:`vista.agentrun` produced."""
        if isinstance(record, Declaration):
            self.record_declaration(record, run=run, received_at=received_at)
        elif isinstance(record, Call):
            self.record_call(record, run=run, source=source, received_at=received_at)
        else:
            raise StoreError(
                f"a store records a Declaration or a Call, got {type(record).__name__}"
            )

    def record_all(
        self,
        records: Iterable[Declaration | Call],
        *,
        run: str,
        source: str | None = None,
    ) -> None:
        for one in records:
            self.record(one, run=run, source=source)

    # ----------------------------------------------------------- the reading

    def board(self) -> dict[str, Any]:
        """The whole known board, in one call, with no stream and no agent.

        Servers, their tools, each tool's latest reported status and when it was
        last heard from -- which is what the page is painted from before
        anything connects. An empty store answers an empty board, never an
        error.
        """
        servers = self._conn.execute(
            "SELECT server, phase, declared, received_at FROM servers "
            "ORDER BY rowid"
        ).fetchall()
        tools = [self._tool_row(row) for row in self._conn.execute(
            "SELECT server, tool, declared, received_at FROM tools ORDER BY rowid"
        ).fetchall()]
        out: list[dict[str, Any]] = []
        for row in servers:
            mine = [t for t in tools if t["server"] == row["server"]]
            out.append({
                "server": row["server"],
                "phase": row["phase"],
                "declared": bool(row["declared"]),
                "tools": mine,
                "idle": sum(1 for t in mine if t["status"] == IDLE),
                "running": sum(1 for t in mine if t["status"] == RUNNING),
                "finished": sum(1 for t in mine if t["status"] == FINISHED),
                "failed": sum(1 for t in mine if t["status"] == FAILED),
            })
        counts = {IDLE: 0, RUNNING: 0, FINISHED: 0, FAILED: 0}
        for tool in tools:
            counts[tool["status"]] = counts.get(tool["status"], 0) + 1
        return {
            "store": str(self.path),
            "servers": out,
            "counts": counts,
            "tools": len(tools),
            "runs": len(self.runs()),
            "reports": self._scalar("SELECT COUNT(*) FROM status_events"),
        }

    def _scalar(self, sql: str, params: tuple = ()) -> int:
        return int(self._conn.execute(sql, params).fetchone()[0])

    def _tool_row(self, row: sqlite3.Row) -> dict[str, Any]:
        """One tool, and the last thing it was told about it.

        No call anywhere means ``idle`` -- *declared and never called*, the word
        :mod:`vista.agentrun` already uses. The store does not write that word
        into a status row, because the emitter never said it.
        """
        latest = self._conn.execute(
            "SELECT * FROM status_events WHERE server = ? AND tool = ? "
            "ORDER BY id DESC LIMIT 1",
            (row["server"], row["tool"]),
        ).fetchone()
        reports = self._scalar(
            "SELECT COUNT(*) FROM status_events WHERE server = ? AND tool = ?",
            (row["server"], row["tool"]),
        )
        calls = self._scalar(
            "SELECT COUNT(DISTINCT run || '#' || call_order) FROM status_events "
            "WHERE server = ? AND tool = ?",
            (row["server"], row["tool"]),
        )
        if latest is None:
            return {
                "server": row["server"],
                "tool": row["tool"],
                "declared": bool(row["declared"]),
                "status": IDLE,
                "call": None,
                "run": None,
                "at": None,
                "progress": None,
                "error": None,
                "ref": None,
                "source": None,
                "received_at": row["received_at"],
                "reports": 0,
                "calls": 0,
            }
        return {
            "server": row["server"],
            "tool": row["tool"],
            "declared": bool(row["declared"]),
            "status": latest["status"],
            "call": latest["call_order"],
            "run": latest["run"],
            # The emitter's own clock, under the name the adapter uses for it.
            "at": latest["reported_at"],
            "progress": latest["progress"],
            "error": latest["error"],
            "ref": latest["ref"],
            "source": latest["source"],
            # Vista's receipt clock: *when it was last heard from*.
            "received_at": latest["received_at"],
            "reports": reports,
            "calls": calls,
        }

    def tool(self, server: str, tool: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT server, tool, declared, received_at FROM tools "
            "WHERE server = ? AND tool = ?",
            (server, tool),
        ).fetchone()
        return None if row is None else self._tool_row(row)

    def statuses(
        self,
        *,
        server: str | None = None,
        tool: str | None = None,
        run: str | None = None,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """The status rows themselves, oldest first. Nothing folded away."""
        where, params = [], []
        for column, value in (("server", server), ("tool", tool), ("run", run)):
            if value is not None:
                where.append(f"{column} = ?")
                params.append(value)
        sql = "SELECT * FROM status_events"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        return [dict(row) for row in self._conn.execute(sql, tuple(params)).fetchall()]

    def latest_per_run(self, server: str, tool: str) -> list[dict[str, Any]]:
        """One row per run of this tool: the proof two runs are two records."""
        rows = self._conn.execute(
            "SELECT * FROM status_events WHERE server = ? AND tool = ? "
            "AND id IN (SELECT MAX(id) FROM status_events "
            "           WHERE server = ? AND tool = ? GROUP BY run) "
            "ORDER BY id",
            (server, tool, server, tool),
        ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------- results and the layout

    def put_blob(
        self,
        kind: str,
        key: str,
        body: Any,
        *,
        reported_at: str | None = None,
        source: str | None = None,
        run: str | None = None,
    ) -> int:
        """Keep one keyed blob, and keep the revision it replaces.

        ``body`` is stored as JSON text and handed back decoded, unchanged. A
        replacement appends to ``blob_revisions``, so writing again is not
        losing what was there -- only a reset removes anything.
        """
        if not isinstance(kind, str) or not kind.strip():
            raise StoreError("a blob needs a kind")
        if not isinstance(key, str) or not key.strip():
            raise StoreError("a blob needs a key")
        try:
            text = json.dumps(body)
        except (TypeError, ValueError) as exc:
            raise StoreError(f"a blob body must be JSON-serialisable: {exc}") from exc
        at = self._now()
        with self._lock, self._conn:
            revision = 1 + self._scalar(
                "SELECT COUNT(*) FROM blob_revisions WHERE kind = ? AND key = ?",
                (kind, key),
            )
            self._conn.execute(
                "INSERT INTO blobs (kind, key, body, reported_at, source, run, "
                " revision, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(kind, key) DO UPDATE SET "
                "  body = excluded.body, reported_at = excluded.reported_at, "
                "  source = excluded.source, run = excluded.run, "
                "  revision = excluded.revision, received_at = excluded.received_at",
                (kind, key, text, reported_at, source, run, revision, at),
            )
            self._conn.execute(
                "INSERT INTO blob_revisions (kind, key, body, reported_at, source, "
                " run, revision, received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, key, text, reported_at, source, run, revision, at),
            )
        return revision

    def get_blob(self, kind: str, key: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM blobs WHERE kind = ? AND key = ?", (kind, key)
        ).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["body"] = json.loads(out["body"])
        return out

    def blobs(self, kind: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM blobs WHERE kind = ? ORDER BY key", (kind,)
        ).fetchall()
        out = []
        for row in rows:
            one = dict(row)
            one["body"] = json.loads(one["body"])
            out.append(one)
        return out

    def blob_history(self, kind: str, key: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM blob_revisions WHERE kind = ? AND key = ? ORDER BY id",
            (kind, key),
        ).fetchall()
        out = []
        for row in rows:
            one = dict(row)
            one["body"] = json.loads(one["body"])
            out.append(one)
        return out

    # The two kinds A16 names, in the vocabulary the rest of Vista speaks.

    def put_result(self, widget: str, result: Any, **kw: Any) -> int:
        """A widget's last result -- the series, the axes, the segments as drawn."""
        return self.put_blob(RESULT, widget, result, **kw)

    def get_result(self, widget: str) -> dict[str, Any] | None:
        return self.get_blob(RESULT, widget)

    def results(self) -> list[dict[str, Any]]:
        return self.blobs(RESULT)

    def put_layout(self, layout: Any, *, name: str = CURRENT, **kw: Any) -> int:
        """The screen itself, so the screen he left is the one he returns to."""
        return self.put_blob(LAYOUT, name, layout, **kw)

    def get_layout(self, name: str = CURRENT) -> dict[str, Any] | None:
        return self.get_blob(LAYOUT, name)

    def layouts(self) -> list[dict[str, Any]]:
        return self.blobs(LAYOUT)

    # ----------------------------------------------------------- the reset

    def reset_all(self) -> None:
        """Empty the whole store. **The watcher's action, and nothing else's.**

        No run, no restart and no agent reaches this; it exists under its own
        name so that clearing can only ever be something somebody asked for.
        """
        with self._lock, self._conn:
            for table in ("status_events", "tools", "servers", "runs",
                          "blobs", "blob_revisions"):
                self._conn.execute(f"DELETE FROM {table}")

    def reset_status(self) -> None:
        """Forget every status, server and tool. Results and layout stay."""
        with self._lock, self._conn:
            for table in ("status_events", "tools", "servers", "runs"):
                self._conn.execute(f"DELETE FROM {table}")

    def reset_results(self) -> None:
        """Empty every widget's result, history included. The layout stays."""
        self._reset_kind(RESULT)

    def reset_result(self, widget: str) -> None:
        """Empty one widget -- the only thing that puts it back to idle."""
        self._reset_key(RESULT, widget)

    def reset_layouts(self) -> None:
        self._reset_kind(LAYOUT)

    def reset_layout(self, name: str = CURRENT) -> None:
        self._reset_key(LAYOUT, name)

    def _reset_kind(self, kind: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM blobs WHERE kind = ?", (kind,))
            self._conn.execute("DELETE FROM blob_revisions WHERE kind = ?", (kind,))

    def _reset_key(self, kind: str, key: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "DELETE FROM blobs WHERE kind = ? AND key = ?", (kind, key)
            )
            self._conn.execute(
                "DELETE FROM blob_revisions WHERE kind = ? AND key = ?", (kind, key)
            )


# --------------------------------------------------------------- the bridge
#
# What an adapter has already folded, said in the two shapes the store writes.
# Neither function derives anything: they rename fields the fold is holding,
# which is the only reason they are allowed to exist next to the fidelity rule.


def call_from_state(state: ToolState) -> Call | None:
    """The last call a tool reported, out of the adapter's own fold.

    ``None`` when nothing has called it -- *declared and never called* is the
    absence of a call, and the store says so by having no status row, not by
    writing an invented one.
    """
    if state.order is None:
        return None
    return Call(
        server=state.server,
        tool=state.tool,
        order=state.order,
        status=state.status,
        at=state.at,
        progress=state.progress,
        error=state.error,
        ref=state.ref,
    )


def record_run_state(
    store: "Store",
    state: RunState,
    *,
    run: str,
    source: str | None = None,
) -> int:
    """A whole finished run into the store. Returns the statuses written.

    Declarations first, so a tool nobody called is on the board, then the last
    status of every tool that was called. Appends: the rows of earlier runs are
    untouched.
    """
    for server in state.servers():
        store.record_declaration(
            Declaration(
                server=server["server"],
                tools=tuple(
                    t["tool"] for t in server["tools"] if t["declared"]
                ),
                phase=server["phase"],
            ),
            run=run,
        )
    written = 0
    for tool_state in state.tools():
        call = call_from_state(tool_state)
        if call is not None:
            store.record_call(call, run=run, source=source)
            written += 1
    return written
