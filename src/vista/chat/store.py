"""The session store: a conversation, appended to, beside the agent that had it.

**This is not the record and must never become it.** The record holds what
tools said about their own work; a conversation is neither a tool nor its work,
so it lives in its own file beside the chat process. That separation is what
lets Vista's API stay six reads with no write route: the only thing in the
system that writes a conversation is the process that is having one.

The discipline inside the file is the record's own, for the same reason it was
chosen there. **Nothing is ever edited.** There is no UPDATE and no DELETE in
this module -- a correction is another turn and a removal is an appended
removal -- because a history that changes is not a history, and a reader who
reopens a session a month later is entitled to the screen they actually saw.
A test reads this file's own source and fails if either word appears.

Two small decisions carry more than they look like:

* **A turn stores the data model it was bound to, not just its structure.**
  Replay is then a read of this file with the model stopped and the network to
  Qanat and Lemma cut. Storing only addresses would make history a fresh fetch
  wearing yesterday's date.
* **A Vista session id IS the provider's session id.** One thread is one
  provider session, resumed by that id -- not one context forever and not a new
  context per question. Minting a second id here would mean keeping a mapping
  between two names for one thing, which is the beginning of them disagreeing.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

#: Bumped when the tables change shape, so an older chat process meeting a
#: newer file says so rather than guessing at a column.
SCHEMA_VERSION = 1

#: The reader's override, before the XDG default is consulted.
PATH_ENV = "VISTA_SESSIONS"

#: What an appended row is. A turn is a question answered; a *removal* is the
#: appended fact that a reader took one back. There is deliberately no fourth
#: kind: anything else a reader wants to say about a turn is another turn.
TURN = "turn"
REMOVAL = "removal"
KINDS = (TURN, REMOVAL)

#: What a reader can say about a whole thread. Each is the appended fact that
#: they said it; its opposite is another mark, never the absence of this one.
DROPPED = "dropped"
KEPT = "kept"
PINNED = "pinned"
UNPINNED = "unpinned"
MARKS = (DROPPED, KEPT, PINNED, UNPINNED)

SCHEMA = """
CREATE TABLE IF NOT EXISTS session_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One conversation. `id` is handed to the provider as its own session id, so
-- there is one name for one thread and no mapping to keep honest.
CREATE TABLE IF NOT EXISTS sessions (
    id        TEXT PRIMARY KEY,
    title     TEXT NOT NULL,
    opened_at TEXT NOT NULL
);

-- One turn, as it happened. `messages` and `data` are stored as the TEXT they
-- were serialised to and handed back as that same text, which is what makes
-- replay byte-identical rather than merely equivalent: a dict round-tripped
-- through JSON twice can reorder keys, and a reader comparing two screens
-- would have no way to tell that apart from a changed answer.
CREATE TABLE IF NOT EXISTS turns (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    kind       TEXT NOT NULL,
    at         TEXT NOT NULL,
    asked      TEXT NOT NULL,
    messages   TEXT NOT NULL,
    data       TEXT NOT NULL,
    about      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_session ON turns (session_id, seq);

-- What a reader said ABOUT a thread, as opposed to in it: that they are done
-- with it, or that it is one of the few they keep at the top. Appended like
-- everything else here, and the newest mark of a kind wins when the list is
-- read -- so unpinning is a new mark rather than an erased one, and a thread
-- a reader dropped and opened again still has the dropping in its file.
CREATE TABLE IF NOT EXISTS marks (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    mark       TEXT NOT NULL,
    at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS marks_session ON marks (session_id, seq);
"""


class SessionRefused(ValueError):
    """A turn or a session that cannot be stored, refused with the reason."""


@dataclass(frozen=True)
class Session:
    """One thread. ``id`` is also the provider's session id."""

    id: str
    title: str
    opened_at: str
    turns: int = 0
    #: Whether the reader asked for this one at the top of the rail.
    pinned: bool = False
    #: Whether the reader is done with it. A dropped thread is not offered and
    #: not deleted; see :meth:`Store.append_mark`.
    dropped: bool = False


@dataclass(frozen=True)
class Turn:
    """One question and the answer that was put on screen for it.

    ``messages`` and ``data`` are the parsed forms for a caller that wants to
    work with them; ``messages_json`` and ``data_json`` are the bytes as they
    were stored, which is what a replay serves and what the replay test
    compares. Both are here on purpose: a caller that re-serialises the parsed
    form has quietly stopped replaying and started re-rendering.
    """

    seq: int
    session_id: str
    kind: str
    at: str
    asked: str
    messages: list[dict[str, Any]]
    data: dict[str, Any]
    about: dict[str, Any]
    messages_json: str
    data_json: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "session": self.session_id,
            "kind": self.kind,
            "at": self.at,
            "asked": self.asked,
            "messages": self.messages,
            "data": self.data,
            "about": self.about,
        }


def default_path() -> Path:
    """Where the sessions live when nobody has said.

    Beside the record rather than inside it, and outside the checkout for the
    same reason the record is: a history a ``git clean`` can delete is not a
    history.
    """
    override = os.environ.get(PATH_ENV)
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    return Path(base).expanduser() / "vista" / "sessions.sqlite3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    """A fresh session id, in the shape the provider requires of one.

    The Claude Code CLI takes its session id as a UUID, so the id is minted in
    that shape **here**, once, and then used as both names for the thread. This
    is the one identifier in the estate Vista does mint, and it is allowed to:
    a conversation is Vista's own thing, not a word borrowed from another tool.
    """
    return str(uuid.uuid4())


class Store:
    """The append-only session file, opened on one path."""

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
                "SELECT value FROM session_meta WHERE key = 'schema_version'"
            ).fetchone()
            if found is None:
                self._db.execute(
                    "INSERT INTO session_meta (key, value) VALUES "
                    "('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            elif int(found["value"]) > SCHEMA_VERSION:
                raise SessionRefused(
                    f"{self.path} was written by a newer Vista "
                    f"(schema {found['value']}, this one reads {SCHEMA_VERSION})"
                )
            self._db.commit()

    # ------------------------------------------------------------- append

    def open_session(self, title: str, *, session_id: str | None = None) -> Session:
        """Start a thread and return it, id and all.

        The id is the provider's. A caller may supply one -- which is how a
        reader resumes a thread whose provider session they already know -- and
        otherwise it is minted here.
        """
        if not isinstance(title, str) or not title.strip():
            raise SessionRefused("a session needs a title; the first question is one")
        sid = session_id or new_id()
        at = _now()
        with self._lock:
            held = self._db.execute(
                "SELECT id FROM sessions WHERE id = ?", (sid,)
            ).fetchone()
            if held is not None:
                raise SessionRefused(f"session {sid} is already open")
            self._db.execute(
                "INSERT INTO sessions (id, title, opened_at) VALUES (?, ?, ?)",
                (sid, title.strip(), at),
            )
            self._db.commit()
        return Session(sid, title.strip(), at, 0)

    def append_turn(
        self,
        session_id: str,
        asked: str,
        messages: list[dict[str, Any]],
        data: dict[str, Any],
        *,
        about: dict[str, Any] | None = None,
        kind: str = TURN,
    ) -> Turn:
        """Record one turn and return it. The only write path in this module.

        It refuses rather than repairs. A turn naming a session nobody opened,
        a kind this store does not keep, or a message list that will not
        survive JSON is a turn that would replay as something other than what
        happened, and a wrong history is worse than a missing one.
        """
        if kind not in KINDS:
            raise SessionRefused(
                f"no such turn kind {kind!r}; a session keeps {', '.join(KINDS)}"
            )
        if not isinstance(asked, str):
            raise SessionRefused("a turn needs the question as it was asked")
        try:
            messages_json = json.dumps(messages, ensure_ascii=False, sort_keys=True)
            data_json = json.dumps(data, ensure_ascii=False, sort_keys=True)
            about_json = json.dumps(about or {}, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise SessionRefused(f"this turn will not survive JSON: {exc}") from exc

        at = _now()
        with self._lock:
            known = self._db.execute(
                "SELECT id FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
            if known is None:
                raise SessionRefused(f"no session {session_id!r} is open")
            cur = self._db.execute(
                "INSERT INTO turns (session_id, kind, at, asked, messages, data, "
                "about) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, kind, at, asked, messages_json, data_json, about_json),
            )
            self._db.commit()
            seq = int(cur.lastrowid or 0)
        return Turn(
            seq, session_id, kind, at, asked,
            json.loads(messages_json), json.loads(data_json),
            json.loads(about_json), messages_json, data_json,
        )

    def append_removal(self, session_id: str, seq: int, why: str = "") -> Turn:
        """Take a turn back by appending the fact that it was taken back.

        **A removal is a statement, not an absence.** Deleting the row would
        leave a reader looking at a session with a hole in it and no way to
        know whether the hole was a removal or a bug; an appended removal makes
        the taking-back itself part of the history, which is what it is.
        """
        return self.append_turn(
            session_id,
            "",
            [],
            {},
            about={"removes": int(seq), "why": why},
            kind=REMOVAL,
        )

    def append_mark(self, session_id: str, mark: str) -> str:
        """Say something about a whole thread: drop it, keep it, pin it.

        **Dropping a thread appends the dropping; it does not delete the
        thread.** Everything the agent answered in it is history, and history a
        reader can make disappear is history nobody can cite. So the thread
        stops being offered in the rail and its turns stay exactly where they
        are, which also means a reader who drops one by accident has lost
        nothing -- :meth:`append_mark` with ``KEPT`` brings it back.
        """
        if mark not in MARKS:
            raise SessionRefused(f"a thread cannot be marked {mark!r}")
        if self.session(session_id) is None:
            raise SessionRefused(f"there is no thread {session_id!r} to mark")
        at = _now()
        with self._lock:
            self._db.execute(
                "INSERT INTO marks (session_id, mark, at) VALUES (?, ?, ?)",
                (session_id, mark, at),
            )
            self._db.commit()
        return at

    # --------------------------------------------------------------- read

    def marks(self) -> dict[str, dict[str, str]]:
        """The standing answer for every thread: dropped or not, pinned or not.

        Two questions, answered separately out of the same appended rows, since
        pinning a thread and dropping it are different sentences and a reader
        may have said both at different times.
        """
        with self._lock:
            rows = self._db.execute(
                "SELECT session_id, mark FROM marks ORDER BY seq"
            ).fetchall()
        standing: dict[str, dict[str, str]] = {}
        for row in rows:
            said = standing.setdefault(row["session_id"], {})
            if row["mark"] in (DROPPED, KEPT):
                said["here"] = row["mark"]
            else:
                said["top"] = row["mark"]
        return standing

    def sessions(self, *, limit: int = 200,
                 include_dropped: bool = False) -> list[Session]:
        """Every thread a reader still keeps: pinned ones first, then newest.

        A dropped thread is absent rather than deleted, and ``include_dropped``
        is how an audit sees it -- the same honesty :meth:`turns` offers for a
        removed turn.
        """
        with self._lock:
            rows = self._db.execute(
                "SELECT s.id, s.title, s.opened_at, "
                "  (SELECT COUNT(*) FROM turns t WHERE t.session_id = s.id "
                "   AND t.kind = ?) AS turns "
                "FROM sessions s ORDER BY s.opened_at DESC, s.rowid DESC",
                (TURN,),
            ).fetchall()
        standing = self.marks()
        kept = [
            Session(r["id"], r["title"], r["opened_at"], int(r["turns"]),
                    pinned=standing.get(r["id"], {}).get("top") == PINNED,
                    dropped=standing.get(r["id"], {}).get("here") == DROPPED)
            for r in rows
            if include_dropped
            or standing.get(r["id"], {}).get("here") != DROPPED
        ]
        # **Pinned first, and order preserved inside each group.** A reader
        # pins the two or three threads they live in; everything else stays in
        # the order it was last opened, because a pin is a statement about a
        # few threads and not a re-sort of all of them.
        kept.sort(key=lambda s: 0 if s.pinned else 1)
        return kept[: int(limit)]

    def session(self, session_id: str) -> Session | None:
        with self._lock:
            row = self._db.execute(
                "SELECT s.id, s.title, s.opened_at, "
                "  (SELECT COUNT(*) FROM turns t WHERE t.session_id = s.id "
                "   AND t.kind = ?) AS turns "
                "FROM sessions s WHERE s.id = ?",
                (TURN, session_id),
            ).fetchone()
        if row is None:
            return None
        return Session(row["id"], row["title"], row["opened_at"], int(row["turns"]))

    def turns(self, session_id: str, *, include_removed: bool = False) -> list[Turn]:
        """A session's turns in the order they happened.

        Removals are *applied* by default rather than hidden: a turn somebody
        took back is not shown, and the removal row that says so stays in the
        file. ``include_removed`` is for the test and for anybody auditing what
        actually happened, which is the only honest way to offer this at all.
        """
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM turns WHERE session_id = ? ORDER BY seq",
                (session_id,),
            ).fetchall()
        got = [self._turn(r) for r in rows]
        if include_removed:
            return got
        removed = {
            int(t.about["removes"])
            for t in got
            if t.kind == REMOVAL and "removes" in t.about
        }
        return [t for t in got if t.kind == TURN and t.seq not in removed]

    def turn(self, seq: int) -> Turn | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM turns WHERE seq = ?", (int(seq),)
            ).fetchone()
        return self._turn(row) if row is not None else None

    def count(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS n FROM turns").fetchone()
        return int(row["n"])

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ------------------------------------------------------------ private

    @staticmethod
    def _turn(row: sqlite3.Row) -> Turn:
        return Turn(
            seq=int(row["seq"]),
            session_id=row["session_id"],
            kind=row["kind"],
            at=row["at"],
            asked=row["asked"],
            messages=json.loads(row["messages"]),
            data=json.loads(row["data"]),
            about=json.loads(row["about"]),
            messages_json=row["messages"],
            data_json=row["data"],
        )
