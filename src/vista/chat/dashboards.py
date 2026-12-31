"""Dashboards: a widget pinned out of a chat, and bound fresh every morning.

**A chat turn is frozen and a dashboard is live**, and that is not an
inconsistency -- they answer different questions. A turn says *what it said
then*, so it keeps the data model it was bound to. A pin says *watch this for
me*, so it keeps only the question: the composition and its addresses, and
nothing else. Opening a dashboard binds those addresses again, through
:mod:`vista.chat.binding`, against the record as it stands today.

That one sentence decides the whole shape of this module:

* **A pin copies the question, not the answer.** :meth:`Store.pin` refuses a
  composition that carries a data model at all -- an ``updateDataModel``
  message, a ``contents`` key, anything that looks like a value -- rather than
  dropping it quietly. A dashboard holding yesterday's numbers under today's
  date is the one failure it exists to prevent, and a refusal at the door is
  the only place that can be caught before a reader believes it.
* **Pinning leaves the turn untouched.** Nothing here reads or writes the
  session store. The composition arrives as JSON in the request body, is held
  against the catalog, and is appended here; the turn it came from is recorded
  as a *reference* (session and seq) so a reader can get back to what it said
  then, and is never fetched, edited or copied into.
* **A dashboard is a route.** Its id is a slug of its name, so
  ``/chat/dashboards/the-pipeline`` can be bookmarked, put in a cron report and
  pointed at by the agent. A board whose id was a random number would be a
  board nobody could name out loud.

The discipline inside the file is the session store's, for the same reason it
was chosen there: **nothing is ever edited.** There is no UPDATE and no DELETE
in this module -- unpinning a widget appends a removal -- because a dashboard
that changes shape with no record of the change is a dashboard whose reader
cannot tell a deliberate tidy-up from a bug. A test reads this module's own
source and fails if either word appears in it.

This is the chat process's file, not Vista's. **Vista's API gains no write
route**: the six reads are untouched and the only thing in the system that
writes a dashboard is the process a person is talking to. ``routes()`` is a
standalone function returning Starlette routes precisely so the chat process
mounts them without this module knowing anything about that process.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from vista.chat.binding import (
    CREATE_SURFACE,
    UPDATE_COMPONENTS,
    UPDATE_DATA_MODEL,
    Binder,
    BindingRefused,
)
from vista.core import catalog

#: Bumped when the tables change shape, so an older process meeting a newer
#: file says so rather than guessing at a column.
SCHEMA_VERSION = 1

#: The reader's override, before the XDG default is consulted.
PATH_ENV = "VISTA_DASHBOARDS"

#: What an appended row is. A *pin* is a composition somebody asked to keep
#: watching; a *removal* is the appended fact that they stopped. There is
#: deliberately no third kind: re-ordering, renaming or re-pointing a widget is
#: a new pin and a removal, which is also the only form of those a reader can
#: audit afterwards.
PIN = "pin"
REMOVAL = "removal"
KINDS = (PIN, REMOVAL)

#: The keys a composed surface uses for its data. A pin carrying any of them is
#: a pin carrying an answer, and is refused by name so the caller is told which
#: word gave it away rather than merely told no.
VALUE_KEYS = (UPDATE_DATA_MODEL, "contents", "dataModel", "data", "values")

SCHEMA = """
CREATE TABLE IF NOT EXISTS dashboard_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One dashboard. `id` is a slug of the name and therefore the route, so there
-- is one name for one board and nothing to keep in step with anything.
CREATE TABLE IF NOT EXISTS boards (
    id        TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    opened_at TEXT NOT NULL
);

-- One appended entry: a pin, or the removal of one. `composition` is the TEXT
-- it was serialised to and is handed back as that same text, so what is bound
-- tomorrow is the arrangement that was pinned and not a round-trip of it.
-- There is no `data` column, and that absence is the design: a dashboard that
-- could store a value would eventually show one.
CREATE TABLE IF NOT EXISTS entries (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    board_id    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    at          TEXT NOT NULL,
    composition TEXT NOT NULL,
    about       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_board ON entries (board_id, seq);
"""


class DashboardRefused(ValueError):
    """A board or a pin that cannot be stored, refused with the reason named.

    Raised rather than repaired, for the catalog's own reason: a dashboard that
    silently dropped the half of a pin it did not understand would come back
    tomorrow answering a different question with no sign that it had changed.
    """


@dataclass(frozen=True)
class Board:
    """One dashboard. ``id`` is also its route."""

    id: str
    name: str
    opened_at: str
    pinned: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "opened_at": self.opened_at,
                "pinned": self.pinned}


@dataclass(frozen=True)
class Pin:
    """One pinned composition, and the turn it was taken out of.

    ``composition`` is the parsed form for a caller that wants to work with it;
    ``composition_json`` is the bytes as they were stored. Both are here for
    the session store's reason -- a caller that re-serialises the parsed form
    has quietly stopped replaying a pin and started rewriting one.
    """

    seq: int
    board_id: str
    kind: str
    at: str
    composition: dict[str, Any]
    about: dict[str, Any]
    composition_json: str

    def as_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "board": self.board_id, "kind": self.kind,
                "at": self.at, "composition": self.composition,
                "about": self.about}


def default_path() -> Path:
    """Where the dashboards live when nobody has said.

    Beside the sessions rather than inside them: a thread and a board have
    different lifetimes, and a board that disappeared because a conversation
    was cleared would be a board nobody could trust to still be there.
    """
    override = os.environ.get(PATH_ENV)
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    return Path(base).expanduser() / "vista" / "dashboards.sqlite3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def slug(name: str) -> str:
    """A board's name as the route it will be bookmarked at.

    **The id is derived from the name and not minted**, because a dashboard is
    something a person says out loud -- "look at the pipeline board" -- and a
    route they cannot predict is a route they will never type. Two boards that
    slug the same are refused at :meth:`Store.open_board` rather than
    numbered, since two boards a reader cannot tell apart is the real problem
    and a suffix only hides it.
    """
    made = re.sub(r"[^a-z0-9]+", "-", str(name).strip().lower()).strip("-")
    if not made:
        raise DashboardRefused(
            f"{name!r} leaves nothing that can be a route; a dashboard is "
            "named by something a reader can type"
        )
    return made


def surface_id(board_id: str, seq: int) -> str:
    """How a pinned widget's surface is named: by its board and its pin.

    Named after the pin rather than after the turn, deliberately. The turn's
    own surface still exists in the history with its frozen data on it, and two
    surfaces sharing one id would be a replayed turn and a live dashboard
    overwriting each other the moment both were open.
    """
    return f"board:{board_id}:{seq}"


# --------------------------------------------------------------- the store


class Store:
    """The append-only dashboard file, opened on one path."""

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
                "SELECT value FROM dashboard_meta WHERE key = 'schema_version'"
            ).fetchone()
            if found is None:
                self._db.execute(
                    "INSERT INTO dashboard_meta (key, value) VALUES "
                    "('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
            elif int(found["value"]) > SCHEMA_VERSION:
                raise DashboardRefused(
                    f"{self.path} was written by a newer Vista "
                    f"(schema {found['value']}, this one reads {SCHEMA_VERSION})"
                )
            self._db.commit()

    # ------------------------------------------------------------- append

    def open_board(self, name: str, *, board_id: str | None = None) -> Board:
        """Start a dashboard and return it, route and all."""
        if not isinstance(name, str) or not name.strip():
            raise DashboardRefused("a dashboard needs a name; it is also its route")
        bid = slug(board_id or name)
        at = _now()
        with self._lock:
            held = self._db.execute(
                "SELECT id FROM boards WHERE id = ?", (bid,)
            ).fetchone()
            if held is not None:
                raise DashboardRefused(f"dashboard {bid!r} already exists")
            self._db.execute(
                "INSERT INTO boards (id, name, opened_at) VALUES (?, ?, ?)",
                (bid, name.strip(), at),
            )
            self._db.commit()
        return Board(bid, name.strip(), at, 0)

    def pin(
        self,
        board_id: str,
        composition: Any,
        *,
        about: dict[str, Any] | None = None,
    ) -> Pin:
        """Keep one composition on a board. The only write path in this module.

        What is kept is the arrangement and its addresses. The check that it
        carries no values is done **here**, at the door, rather than on the way
        out: a pin that reached the file with a number in it would be a number
        this process could later serve under today's date, and no amount of
        care at read time can undo that.
        """
        board = self.board(board_id)
        if board is None:
            raise DashboardRefused(f"no dashboard {board_id!r}")
        held = check_composition(composition)
        try:
            composition_json = json.dumps(held, ensure_ascii=False, sort_keys=True)
            about_json = json.dumps(about or {}, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise DashboardRefused(f"this pin will not survive JSON: {exc}") from exc

        at = _now()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO entries (board_id, kind, at, composition, about) "
                "VALUES (?, ?, ?, ?, ?)",
                (board.id, PIN, at, composition_json, about_json),
            )
            self._db.commit()
            seq = int(cur.lastrowid or 0)
        return Pin(seq, board.id, PIN, at, json.loads(composition_json),
                   json.loads(about_json), composition_json)

    def append_removal(self, board_id: str, seq: int, why: str = "") -> Pin:
        """Take a widget off a board by appending the fact that it came off.

        **A removal is a statement, not an absence.** Deleting the row would
        leave a reader looking at a board that used to have six widgets and now
        has five, with no way to tell a deliberate removal from a lost write --
        and a dashboard somebody checks every morning is exactly the screen
        where that distinction matters.
        """
        board = self.board(board_id)
        if board is None:
            raise DashboardRefused(f"no dashboard {board_id!r}")
        at = _now()
        about_json = json.dumps({"removes": int(seq), "why": why},
                                ensure_ascii=False, sort_keys=True)
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO entries (board_id, kind, at, composition, about) "
                "VALUES (?, ?, ?, ?, ?)",
                (board.id, REMOVAL, at, "{}", about_json),
            )
            self._db.commit()
            made = int(cur.lastrowid or 0)
        return Pin(made, board.id, REMOVAL, at, {}, json.loads(about_json), "{}")

    # --------------------------------------------------------------- read

    def boards(self, *, limit: int = 200) -> list[Board]:
        """Every dashboard, newest first, with how many widgets each holds."""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, name, opened_at FROM boards "
                "ORDER BY opened_at DESC, rowid DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        # The count is *after* removals are applied, which is why it is counted
        # from the same reader that applies them rather than in SQL: two places
        # deciding what is on a board is two answers to one question.
        return [
            Board(r["id"], r["name"], r["opened_at"], len(self.pins(r["id"])))
            for r in rows
        ]

    def board(self, board_id: str) -> Board | None:
        with self._lock:
            row = self._db.execute(
                "SELECT id, name, opened_at FROM boards WHERE id = ?",
                (str(board_id),),
            ).fetchone()
        if row is None:
            return None
        return Board(row["id"], row["name"], row["opened_at"],
                     len(self.pins(row["id"])))

    def pins(self, board_id: str, *, include_removed: bool = False) -> list[Pin]:
        """What is on a board, in the order it was pinned.

        Removals are *applied* by default rather than hidden; the removal rows
        stay in the file. ``include_removed`` is for the test and for anybody
        auditing what actually happened, which is the only honest way to offer
        this at all.
        """
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM entries WHERE board_id = ? ORDER BY seq",
                (str(board_id),),
            ).fetchall()
        got = [self._pin(r) for r in rows]
        if include_removed:
            return got
        removed = {
            int(p.about["removes"])
            for p in got
            if p.kind == REMOVAL and "removes" in p.about
        }
        return [p for p in got if p.kind == PIN and p.seq not in removed]

    def entry(self, seq: int) -> Pin | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM entries WHERE seq = ?", (int(seq),)
            ).fetchone()
        return self._pin(row) if row is not None else None

    def count(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS n FROM entries").fetchone()
        return int(row["n"])

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ------------------------------------------------------------ private

    @staticmethod
    def _pin(row: sqlite3.Row) -> Pin:
        return Pin(
            seq=int(row["seq"]),
            board_id=row["board_id"],
            kind=row["kind"],
            at=row["at"],
            composition=json.loads(row["composition"]),
            about=json.loads(row["about"]),
            composition_json=row["composition"],
        )


# ------------------------------------------------------- what a pin may be


def check_composition(composition: Any) -> dict[str, Any]:
    """Hold one composition against the catalog, and against the pin's own rule.

    Two things are checked and they are different things. The catalog's check
    is the same one the binder and the renderer make -- a component Vista does
    not advertise, or a property it does not take, is refused in the catalog's
    own words so the caller is told what to fix. The pin's own rule is that
    **there is no data here**: a composition arriving with a data model, or a
    component carrying a value under any of the names a surface uses for one,
    is refused by that name.
    """
    if not isinstance(composition, dict):
        raise DashboardRefused(
            "a pin is a composition: an object with a root and its components"
        )
    root = composition.get("root") or composition.get("rootId")
    components = composition.get("components")
    if not root or not isinstance(components, list) or not components:
        raise DashboardRefused(
            "a pin needs a root and the components under it; got "
            f"{sorted(composition)}"
        )
    for key in VALUE_KEYS:
        if key in composition:
            raise DashboardRefused(
                f"a pin carries the question and not the answer, and this one "
                f"carries {key!r}: a dashboard binds its addresses fresh on "
                "every open, so storing values would mean serving yesterday's "
                "numbers under today's date"
            )

    held: list[dict[str, Any]] = []
    ids: set[str] = set()
    for one in components:
        if not isinstance(one, dict):
            raise DashboardRefused(f"a component is an object; got {one!r}")
        cid = str(one.get("id") or one.get("componentId") or "")
        name = str(one.get("component") or one.get("componentName") or "")
        props = dict(one.get("properties") or one.get("props") or {})
        children = [str(k) for k in (one.get("children")
                                     or one.get("childIds") or [])]
        if not cid:
            raise DashboardRefused(f"a component in this pin has no id: {one!r}")
        if cid in ids:
            raise DashboardRefused(
                f"two components in this pin are both called {cid!r}, so a "
                "parent naming it would be naming either of them"
            )
        ids.add(cid)
        for key in VALUE_KEYS:
            if key in one:
                raise DashboardRefused(
                    f"component {cid!r} carries {key!r}; a pin holds addresses, "
                    "and the values are bound when the dashboard is opened"
                )
        catalog.check(name, props)          # the catalog's own refusal, verbatim
        held.append({"id": cid, "component": name, "properties": props,
                     "children": children})

    named = {kid for one in held for kid in one["children"]}
    missing = sorted(named - ids) + ([] if str(root) in ids else [str(root)])
    if missing:
        raise DashboardRefused(
            "this pin names components it does not carry: "
            f"{', '.join(missing)} -- a dashboard binds no second message, so "
            "a child that was still in flight when the turn ended can never "
            "arrive"
        )
    return {"root": str(root), "components": held}


def surface_of(binder: Binder, pin: Pin) -> list[dict[str, Any]]:
    """One pinned composition, bound against the record as it stands now.

    **This is where a dashboard differs from a history.** The same three
    messages are built every time it is asked for, and the third one -- the
    data model -- is filled by the binder from the six reads at the moment of
    the call. Nothing cached, nothing stored, nothing carried over from the
    turn the composition came out of.
    """
    surface = surface_id(pin.board_id, pin.seq)
    composed = [
        {CREATE_SURFACE: {"surfaceId": surface, "root": pin.composition["root"]}},
        {UPDATE_COMPONENTS: {"surfaceId": surface,
                             "components": pin.composition["components"]}},
    ]
    bound, _ = binder.bind(composed)
    return bound


# -------------------------------------------------------------- the routes


def routes(store: Store, binder: Binder) -> list[Route]:
    """The dashboard routes, for whatever process is doing the writing.

    Standalone on purpose: the chat process mounts these beside its own, and
    this module knows nothing about that process -- which is what lets the
    boards be tested, and served, without one. They are under ``/chat`` for the
    reason the session routes are: a route that *does* something must never be
    confusable with one of Vista's six reads.

    ========================================================  ==================
    ``GET  /chat/dashboards``                                 every board
    ``POST /chat/dashboards``                                 make one
    ``GET  /chat/dashboards/{board}``                         what is pinned to it
    ``POST /chat/dashboards/{board}/pins``                    pin a composition
    ``POST /chat/dashboards/{board}/pins/{seq}/remove``       append a removal
    ``GET  /chat/dashboards/{board}/surface``                 the same, bound now
    ========================================================  ==================
    """

    async def boards(request: Request) -> Response:
        if request.method == "POST":
            body = await _body(request)
            name = str(body.get("name") or body.get("title") or "").strip()
            if not name:
                return _answer(request, {
                    "error": "a dashboard needs a name; it is also its route"},
                    status_code=400)
            try:
                made = store.open_board(name, board_id=body.get("id") or None)
            except DashboardRefused as exc:
                return _answer(request, {"error": str(exc)}, status_code=400)
            return _answer(request, made.as_dict(), status_code=201)
        return _answer(request, {"dashboards": [b.as_dict() for b in store.boards()]})

    async def board(request: Request) -> Response:
        """One board's pins, as pinned. **No values here, and that is the point.**

        A reader asking what is *on* a board is asking about its arrangement;
        asking what it *says* is the surface route below, which binds. Keeping
        them apart is what makes it checkable that the file holds no data.
        """
        bid = request.path_params["board"]
        found = store.board(bid)
        if found is None:
            return _answer(request, {"error": f"no dashboard {bid!r}"},
                           status_code=404)
        return _answer(request, {
            "dashboard": found.as_dict(),
            "pins": [p.as_dict() for p in store.pins(found.id)],
        })

    async def pin(request: Request) -> Response:
        bid = request.path_params["board"]
        if store.board(bid) is None:
            return _answer(request, {"error": f"no dashboard {bid!r}"},
                           status_code=404)
        body = await _body(request)
        composition = body.get("composition")
        # The turn is recorded as a REFERENCE and never read: pinning must
        # leave the chat turn untouched, and the honest form of that is a
        # module with no way to reach the session store at all.
        about = {"turn": body.get("turn") or {},
                 "asked": str(body.get("asked") or "")}
        try:
            made = store.pin(bid, composition, about=about)
        except (DashboardRefused, catalog.CatalogRefused) as exc:
            return _answer(request, {"error": str(exc)}, status_code=400)
        return _answer(request, made.as_dict(), status_code=201)

    async def remove(request: Request) -> Response:
        bid = request.path_params["board"]
        body = await _body(request)
        try:
            made = store.append_removal(
                bid, int(request.path_params["seq"]),
                why=str(body.get("why") or ""))
        except DashboardRefused as exc:
            return _answer(request, {"error": str(exc)}, status_code=400)
        return _answer(request, made.as_dict(), status_code=201)

    async def surface(request: Request) -> Response:
        """Every pinned composition on one board, bound against today's record.

        One surface per pin rather than one for the board: a pin is a question
        somebody asked once, and merging six of them into a single surface
        would mean a widget removed tomorrow changed the ids of the five
        around it.
        """
        bid = request.path_params["board"]
        found = store.board(bid)
        if found is None:
            return _answer(request, {"error": f"no dashboard {bid!r}"},
                           status_code=404)
        out: list[dict[str, Any]] = []
        for one in store.pins(found.id):
            entry: dict[str, Any] = {
                "pin": one.seq,
                "surface": surface_id(found.id, one.seq),
                "at": one.at,
                "about": one.about,
            }
            try:
                entry["messages"] = surface_of(binder, one)
            except (BindingRefused, catalog.CatalogRefused) as exc:
                # A pin whose address has gone is reported in place rather than
                # dropped: a board that quietly loses a widget is a board whose
                # reader believes everything it was watching is still fine.
                entry["refused"] = str(exc)
            out.append(entry)
        return _answer(request, {"dashboard": found.as_dict(), "surfaces": out,
                                 "bound_at": _now()})

    async def preflight(request: Request) -> Response:
        return _answer(request, {}, status_code=204)

    return [
        Route("/chat/dashboards", boards, methods=["GET", "POST", "OPTIONS"]),
        Route("/chat/dashboards/{board}", board, methods=["GET", "OPTIONS"]),
        Route("/chat/dashboards/{board}/pins", pin, methods=["POST", "OPTIONS"]),
        Route("/chat/dashboards/{board}/pins/{seq:int}/remove", remove,
              methods=["POST", "OPTIONS"]),
        Route("/chat/dashboards/{board}/surface", surface,
              methods=["GET", "OPTIONS"]),
    ]


def _answer(request: Request, payload: dict[str, Any], *,
            status_code: int = 200) -> Response:
    """A JSON answer a page on the other port may read.

    **The dashboards page and this process are two origins by design.** Vista
    serves the pages and answers reads; the chat process is the thing that
    writes, and keeping them in separate processes is what lets `vista api` be
    read with the chat stopped. A board page in the page app therefore talks
    across origins, and saying so with a header is honest where proxying it
    through Vista's own app would mean Vista's read-only API carrying a write
    route after all.

    The echo is of the asking origin rather than ``*`` so a reader can see in
    the response which page was served, and both processes bind loopback only.
    """
    if status_code == 204:
        made: Response = Response(status_code=204)
    else:
        made = JSONResponse(payload, status_code=status_code)
    origin = request.headers.get("origin")
    if origin:
        made.headers["access-control-allow-origin"] = origin
        made.headers["vary"] = "origin"
        made.headers["access-control-allow-headers"] = "content-type"
        made.headers["access-control-allow-methods"] = "GET, POST, OPTIONS"
    return made


async def _body(request: Request) -> dict[str, Any]:
    try:
        got = await request.json()
    except Exception:  # noqa: BLE001 - a bad body is a 400, not a traceback
        return {}
    return got if isinstance(got, dict) else {}
