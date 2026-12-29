"""The content gateway: bytes borrowed from the tool that owns them.

One door, one rule: **Vista does not keep content.** A fetcher asks the owning
tool through the tool's own surface -- Qanat's ``reading`` functions, Vela's
drawn chart, Lemma's returned result -- and the answer is handed on. The cache
below is keyed by address and is **never authoritative**: empty it mid-session
and a reader sees exactly the same thing, one fetch slower. That property is
the test, because it is the only thing that distinguishes a cache from a copy.

Why it matters beyond tidiness: a copy is a second truth. A filing Qanat has
since corrected would sit in Vista's copy looking as authoritative as the real
one, and nothing on the screen would say which a reader was looking at.

A fetcher that cannot reach its owner says so -- the owner's own error sentence,
with the address -- and never returns a blank document. *Not reachable* and
*empty* are different facts about a filing.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from vista.core.address import Address, parse
from vista.core.projections.artifacts import OWNS, Artifacts


@dataclass
class Content:
    """What an owner handed back, and whose words it is."""

    address: str
    owner: str
    #: ``text``, ``json`` or ``svg`` -- what the owner returned, not a guess.
    media: str
    body: Any
    #: The owner's own metadata, untouched.
    about: dict[str, Any]
    #: Whether this answer came from the cache. Shown, not hidden: a reader of
    #: a live instrument is entitled to know how old an answer is.
    cached: bool = False
    fetched_at: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "owner": self.owner,
            "media": self.media,
            "body": self.body,
            "about": self.about,
            "cached": self.cached,
            "fetched_at": self.fetched_at,
        }


class NotReachable(RuntimeError):
    """The owner could not be asked, or refused. Never an empty document."""


#: One fetcher per kind that has content. Each takes the address and the
#: entry's own fields, and returns :class:`Content`. Adding a kind is an entry
#: here plus a row in :data:`OWNS`; nothing else in Vista changes.
Fetcher = Callable[[Address, dict[str, Any]], Content]
FETCHERS: dict[str, Fetcher] = {}


def fetcher(kind: str) -> Callable[[Fetcher], Fetcher]:
    def register(fn: Fetcher) -> Fetcher:
        FETCHERS[kind] = fn
        return fn

    return register


# ------------------------------------------------------------------ Qanat


@fetcher("section")
def qanat_section(address: Address, about: dict[str, Any]) -> Content:
    """One section's stored text, through Qanat's own reading surface.

    ``project`` must be in ``about`` -- an accession number alone does not say
    which project holds the filing, and Vista will not pick one. Reading never
    takes Qanat's run-log lock.
    """
    accession, section = address.parts
    project_path = about.get("project_path") or about.get("project")
    if not project_path:
        raise NotReachable(
            f"{address} needs the project that holds it; nobody said which"
        )
    try:
        from qanat.project import load
        from qanat.reading import read_section

        from vista.adapters.qanat import _open

        project, root = load(str(project_path))
        store = _open(project.store_url(root))
        answer = read_section(store, project, accession, section)
    except Exception as exc:  # noqa: BLE001 - the owner's own sentence, as given
        raise NotReachable(f"{address}: {exc}") from exc
    body = answer.get("text") if isinstance(answer, dict) else answer
    about_out = {k: v for k, v in (answer or {}).items() if k != "text"} if isinstance(answer, dict) else {}
    return Content(str(address), "qanat", "text", body, about_out)


@fetcher("table")
def qanat_table(address: Address, about: dict[str, Any]) -> Content:
    """The first rows of a table, through Qanat's own catalog.

    This was the one thing a reader could see named everywhere and open
    nowhere: every table page said Qanat owned it and Vista could not ask. It
    can. **The lock that blocks the run log does not block the data** -- the
    meta database his MCP server holds is a different file from the store the
    rows live in, so `store.read` answers with that server running, which was
    checked against his own project rather than assumed.

    A sample is not the table: ``rows`` is how many came back and ``of`` is
    what the catalog said the table holds, and the two are reported separately
    so nobody reads a 20-row window as a 22-row table.
    """
    project_path = about.get("project_path")
    ref = about.get("table") or ".".join(address.parts[1:])
    if not project_path:
        raise NotReachable(
            f"{address} needs the project that holds it; nobody said where it is"
        )
    limit = int(about.get("limit") or 50)
    try:
        from qanat.project import load

        from vista.adapters.qanat import _open

        project, root = load(str(project_path))
        store = _open(project.store_url(root))
        frame = store.read(ref, limit=limit)
    except Exception as exc:  # noqa: BLE001 - the owner's own sentence, as given
        raise NotReachable(f"{address}: {exc}") from exc

    columns = [str(c) for c in frame.columns]
    rows = [[_plain(v) for v in row] for row in frame.itertuples(index=False, name=None)]
    return Content(
        str(address), "qanat", "rows",
        {"columns": columns, "rows": rows},
        {"ref": ref, "rows": len(rows), "of": about.get("rows"), "limit": limit},
    )


def _plain(value: Any) -> Any:
    """A cell as JSON can carry it, without deciding what it means."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


# ------------------------------------------------------------------- Vela


@fetcher("chart")
def vela_chart(address: Address, about: dict[str, Any]) -> Content:
    """The chart **as Vela drew it**. Vista re-plots nothing.

    Vela writes an SVG; the gateway hands that file's text on. Where the
    emitter named the file, that is the file -- Vista does not go looking.
    """
    path = about.get("path") or about.get("svg") or about.get("file")
    if not path:
        raise NotReachable(f"{address}: nobody said where Vela wrote it")
    try:
        with open(str(path), encoding="utf-8") as drawn:
            body = drawn.read()
    except OSError as exc:
        raise NotReachable(f"{address}: {exc}") from exc
    return Content(str(address), "vela", "svg", body, {"path": str(path)})


# ------------------------------------------------------------------ Lemma


@fetcher("result")
def lemma_result(address: Address, about: dict[str, Any]) -> Content:
    """What one Lemma call returned, as the emitter reported it.

    Lemma's functions are pure and their results are not stored anywhere Vista
    can re-ask, so the only honest source is the emitter's own report. When it
    reported none, that is what this says.
    """
    body = about.get("result")
    if body is None:
        raise NotReachable(f"{address}: the emitter reported no result to show")
    return Content(str(address), "lemma", "json", body, {})


# ---------------------------------------------------------------- the door


class Gateway:
    """Fetch an artifact's content from its owner, with a cache you may empty."""

    def __init__(self, artifacts: Artifacts, *, ttl: float = 30.0) -> None:
        self.artifacts = artifacts
        self.ttl = float(ttl)
        self._cache: dict[str, tuple[float, Content]] = {}
        self.fetches = 0
        self.hits = 0

    def fetch(self, address: str, *, refresh: bool = False) -> Content:
        """The content behind one address, from its owner.

        ``refresh`` skips the cache, which is what a reader clicking *reload*
        means and what the test that proves the cache is not a copy uses.
        """
        key = str(address)
        at = parse(key)
        if at.kind not in OWNS:
            raise NotReachable(f"{key} is a {at.kind}; there is nothing to open")
        fetch = FETCHERS.get(at.kind)
        if fetch is None:
            raise NotReachable(f"no fetcher for a {at.kind}; Vista cannot ask for it")

        if not refresh:
            held = self._cache.get(key)
            if held and (time.monotonic() - held[0]) < self.ttl:
                self.hits += 1
                kept = held[1]
                return Content(
                    kept.address, kept.owner, kept.media, kept.body, kept.about,
                    cached=True, fetched_at=kept.fetched_at,
                )

        entry = self.artifacts.of(key)
        about = dict(entry.fields) if entry else {}
        content = fetch(at, about)
        content.fetched_at = time.time()
        self.fetches += 1
        self._cache[key] = (time.monotonic(), content)
        return content

    def empty(self) -> int:
        """Drop every cached answer. Returns how many were dropped.

        Reachable and harmless on purpose: a cache a caller is afraid to empty
        has become a copy.
        """
        count = len(self._cache)
        self._cache.clear()
        return count
