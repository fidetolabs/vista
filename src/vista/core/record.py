"""The record: every fact Vista was told, in the order it was told, and nothing else.

This is the only state Vista may not lose. The three projections, the resolver
and every page are folds over what is here, which is what makes them droppable
and this file load-bearing.

Three rules it is answerable for:

* **It appends.** There is no update and no delete in this module. A later
  statement about a subject is a *later event*, never an overwrite, so the
  history of a run stays readable after the run ends and a second run adds to
  the first instead of replacing it. The only thing that empties anything is
  :meth:`Record.reset`, which takes a confirmation word and is reachable only
  from an explicitly named reset.
* **It keeps the source's words.** ``at`` is the emitter's own clock, copied
  through untouched and ``NULL`` when the emitter sent none -- never a helpful
  substitute. Vista's own receipt clock lives in ``received_at``, which says so
  in its name. ``fields`` holds the source's own words, including its error
  sentences, and an absent optional field is stored absent rather than as zero.
* **A relation is two addresses.** An edge whose ends are not addresses is
  refused at :meth:`Record.append`, which is the check that stops a *label*
  being stored where a *link* belongs. A link is a fact in the record and not a
  thing a page decides; this is where that is enforced.

Nothing here knows a wire format, a status word or what a projection wants.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from vista.core.address import Address, is_address

#: Bumped when the tables below change shape. An older Vista meeting a newer
#: file says so rather than guessing at a column.
SCHEMA_VERSION = 1

#: The watcher's override, before the XDG default is consulted.
PATH_ENV = "VISTA_RECORD"

#: The five edges, and there are five on purpose. Each one is a sentence a
#: source can actually say about two things it knows; anything a page would
#: like to draw but no source states is not an edge.
PRODUCES = "produces"  # a definition produces a table
FEEDS = "feeds"  # a table feeds another table
KEYED_BY = "keyed_by"  # a metric value is keyed by the filing it came from
READ = "read"  # a call read a thing
PRODUCED = "produced"  # a call produced a thing
RAN = "ran"  # a run ran a call
USED = "used"  # a definition used an algorithm to compute what it writes
EDGES = (PRODUCES, FEEDS, KEYED_BY, READ, PRODUCED, RAN, USED)

#: The word :meth:`Record.reset` requires, so that no caller reaches it by
#: passing a default through.
RESET_CONFIRMATION = "yes, drop the record"

SCHEMA = """
CREATE TABLE IF NOT EXISTS record_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One fact, as stated. `seq` is the only order anything downstream may rely
-- on: two emitters' clocks are not comparable and Vista will not pretend they
-- are.
CREATE TABLE IF NOT EXISTS events (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT,           -- the emitter's own clock. NULL when it sent none
    received_at TEXT NOT NULL,  -- Vista's receipt clock, and it says so
    source      TEXT NOT NULL,  -- who said it, in its own name for itself
    subject     TEXT NOT NULL,  -- an address
    kind        TEXT NOT NULL,  -- what the source called this statement
    fields      TEXT NOT NULL   -- the source's own words, as JSON
);
CREATE INDEX IF NOT EXISTS events_subject ON events (subject, seq);
CREATE INDEX IF NOT EXISTS events_source  ON events (source, seq);

-- The links, kept beside the events that stated them so that lineage is a
-- query and not a JSON scan. `seq` points back at the statement, which is how
-- a reader asks *who said these two things are connected*.
CREATE TABLE IF NOT EXISTS relations (
    seq  INTEGER NOT NULL,
    src  TEXT NOT NULL,
    edge TEXT NOT NULL,
    dst  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS relations_src ON relations (src, edge);
CREATE INDEX IF NOT EXISTS relations_dst ON relations (dst, edge);
"""


class EventRefused(ValueError):
    """A statement that cannot be recorded, refused with the reason named."""


@dataclass(frozen=True)
class Event:
    """One statement a source made about one addressed thing.

    ``subject`` and both ends of every relation are addresses, which is why an
    :class:`Event` cannot carry a link to something unnamed.
    """

    source: str
    subject: Address | str
    kind: str
    #: The source's own words. Absent means absent: a field the emitter did not
    #: send is not a key here, and is never a zero.
    fields: dict[str, Any] = field(default_factory=dict)
    #: ``(edge, address)`` pairs, read as *subject --edge--> address*.
    relations: tuple[tuple[str, str], ...] = ()
    #: The emitter's own clock, as it wrote it. ``None`` when it sent none.
    at: str | None = None
    #: Assigned by the record on append, never by a caller.
    seq: int | None = None


def default_path() -> Path:
    """Where the record lives when the watcher has not said.

    Outside the repo, like the store: a record that a ``git clean`` can delete
    is not a record.
    """
    override = os.environ.get(PATH_ENV)
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    return Path(base).expanduser() / "vista" / "record.sqlite3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Record:
    """The append-only event store, opened on one file.

    Safe to open for reading while another process appends: SQLite's WAL mode
    is on, so a reader never blocks a writer and a page being refreshed cannot
    stall an ingest.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else default_path()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(self.path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            if str(self.path) != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            found = self._db.execute(
                "SELECT value FROM record_meta WHERE key = 'schema_version'"
            ).fetchone()
            if found is None:
                self._db.execute(
                    "INSERT INTO record_meta (key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            elif int(found["value"]) > SCHEMA_VERSION:
                raise RuntimeError(
                    f"{self.path} was written by a newer Vista "
                    f"(schema {found['value']}, this one reads {SCHEMA_VERSION})"
                )
            self._db.commit()

    # ------------------------------------------------------------------ write

    def append(self, event: Event) -> int:
        """Record one statement and return its ``seq``.

        The only write path in Vista. It refuses rather than repairs: a subject
        that is not an address, an unknown edge, an end that is not an address
        or a field value that will not survive JSON all raise
        :class:`EventRefused` with the offending part named.
        """
        subject = str(event.subject)
        if not is_address(subject):
            raise EventRefused(f"subject is not an address: {subject!r}")
        if not isinstance(event.kind, str) or not event.kind.strip():
            raise EventRefused("every event needs a kind, in the source's own word")
        if not isinstance(event.source, str) or not event.source.strip():
            raise EventRefused("every event needs a source that names itself")
        for edge, dst in event.relations:
            if edge not in EDGES:
                raise EventRefused(
                    f"no such edge {edge!r}; the record keeps {', '.join(EDGES)}"
                )
            if not is_address(str(dst)):
                raise EventRefused(
                    f"relation {edge!r} points at {dst!r}, which is not an address. "
                    "A link is two addresses; a label belongs in fields."
                )
        try:
            blob = json.dumps(event.fields, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise EventRefused(f"fields will not survive JSON: {exc}") from exc

        with self._lock:
            cur = self._db.execute(
                "INSERT INTO events (at, received_at, source, subject, kind, fields) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (event.at, _now(), event.source, subject, event.kind, blob),
            )
            if cur.lastrowid is None:  # pragma: no cover - sqlite always sets it
                raise EventRefused("the record did not assign a seq")
            seq = int(cur.lastrowid)
            if event.relations:
                self._db.executemany(
                    "INSERT INTO relations (seq, src, edge, dst) VALUES (?, ?, ?, ?)",
                    [(seq, subject, edge, str(dst)) for edge, dst in event.relations],
                )
            self._db.commit()
        return seq

    def reset(self, confirmation: str) -> None:
        """Empty the record. The one named reset, and it is the author's to call.

        Takes :data:`RESET_CONFIRMATION` verbatim so that no write path can
        reach it by passing a default along. Nothing in ingest, the
        projections, the resolver or the API calls this.
        """
        if confirmation != RESET_CONFIRMATION:
            raise PermissionError(
                "the record is emptied only by an explicit reset; "
                f"pass {RESET_CONFIRMATION!r}"
            )
        with self._lock:
            self._db.execute("DELETE FROM relations")
            self._db.execute("DELETE FROM events")
            self._db.execute("DELETE FROM sqlite_sequence WHERE name = 'events'")
            self._db.commit()

    # ------------------------------------------------------------------- read

    def read(
        self,
        after: int = 0,
        *,
        subject: str | None = None,
        prefix: str | None = None,
        source: str | None = None,
        said: dict[str, str] | None = None,
        limit: int | None = None,
    ) -> list[Event]:
        """Events in ``seq`` order, optionally narrowed.

        ``after`` is exclusive, which is what makes a subscriber able to say
        *everything since the last one I saw* and get a replay rather than a
        gap. ``prefix`` matches the start of an address, so ``vista:call/run-7``
        is one run and ``qanat:filing`` is every filing.

        ``said`` narrows by the emitter's **own fields** -- ``{"server":
        "lemma", "tool": "kalman_filter"}`` is every statement about that one
        tool's calls. It exists because a prefix cannot express it: the calls of
        one tool share no address prefix with each other, only a pair of fields,
        and a page may not assemble an address out of two field values to fake
        one. Unknown keys simply match nothing.
        """
        where = ["seq > ?"]
        args: list[Any] = [after]
        if subject:
            where.append("subject = ?")
            args.append(subject)
        if prefix:
            where.append("subject LIKE ?")
            args.append(prefix.replace("%", r"\%") + "%")
        if source:
            where.append("source = ?")
            args.append(source)
        for key, value in (said or {}).items():
            where.append("json_extract(fields, ?) = ?")
            args.extend([f"$.{key}", value])
        sql = f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY seq"
        if limit is not None:
            sql += f" LIMIT {int(limit)}"
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
            links = self._links_for([int(r["seq"]) for r in rows])
        return [self._event(r, links.get(int(r["seq"]), ())) for r in rows]

    def stream(self, after: int = 0, *, batch: int = 500, **narrow: Any) -> Iterator[Event]:
        """The same read, a batch at a time, for a fold over a long record."""
        seq = after
        while True:
            got = self.read(seq, limit=batch, **narrow)
            if not got:
                return
            for event in got:
                yield event
            seq = got[-1].seq or seq

    def relations_of(self, address: str, *, edge: str | None = None) -> list[tuple[str, str]]:
        """``(edge, address)`` pairs stated *about* ``address``, deduplicated.

        Order is the order they were first stated, because that is the only
        order the record knows.
        """
        sql = "SELECT edge, dst FROM relations WHERE src = ?"
        args: list[Any] = [address]
        if edge:
            sql += " AND edge = ?"
            args.append(edge)
        sql += " ORDER BY seq"
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        seen: dict[tuple[str, str], None] = {}
        for row in rows:
            seen.setdefault((row["edge"], row["dst"]), None)
        return list(seen)

    def relations_to(self, address: str, *, edge: str | None = None) -> list[tuple[str, str]]:
        """``(edge, address)`` pairs pointing *at* ``address``.

        The other direction exists because a graph is walked both ways: a table
        is asked what feeds it as often as what it feeds.
        """
        sql = "SELECT edge, src FROM relations WHERE dst = ?"
        args: list[Any] = [address]
        if edge:
            sql += " AND edge = ?"
            args.append(edge)
        sql += " ORDER BY seq"
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        seen: dict[tuple[str, str], None] = {}
        for row in rows:
            seen.setdefault((row["edge"], row["src"]), None)
        return list(seen)

    def subjects(self, prefix: str = "") -> list[str]:
        """Every address the record has heard of, in first-mention order."""
        with self._lock:
            rows = self._db.execute(
                "SELECT subject, MIN(seq) AS first FROM events "
                "WHERE subject LIKE ? GROUP BY subject ORDER BY first",
                (prefix.replace("%", r"\%") + "%",),
            ).fetchall()
        return [r["subject"] for r in rows]

    def last_seq(self) -> int:
        """The newest ``seq``, or 0 on an empty record."""
        with self._lock:
            row = self._db.execute("SELECT MAX(seq) AS s FROM events").fetchone()
        return int(row["s"] or 0)

    def count(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS n FROM events").fetchone()
        return int(row["n"])

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---------------------------------------------------------------- private

    def _links_for(self, seqs: list[int]) -> dict[int, tuple[tuple[str, str], ...]]:
        if not seqs:
            return {}
        marks = ",".join("?" * len(seqs))
        rows = self._db.execute(
            f"SELECT seq, edge, dst FROM relations WHERE seq IN ({marks}) ORDER BY rowid",
            seqs,
        ).fetchall()
        out: dict[int, list[tuple[str, str]]] = {}
        for row in rows:
            out.setdefault(int(row["seq"]), []).append((row["edge"], row["dst"]))
        return {k: tuple(v) for k, v in out.items()}

    @staticmethod
    def _event(row: sqlite3.Row, links: tuple[tuple[str, str], ...]) -> Event:
        return Event(
            source=row["source"],
            subject=row["subject"],
            kind=row["kind"],
            fields=json.loads(row["fields"]),
            relations=links,
            at=row["at"],
            seq=int(row["seq"]),
        )
