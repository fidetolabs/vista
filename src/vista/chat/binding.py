"""The binder: the agent names addresses, and Vista fetches what they hold.

This is the whole safety argument made mechanical. The agent composes a surface
whose components carry **addresses** -- ``qanat:table/check/metrics.pe`` -- and
not one value. Before the message reaches the renderer it passes through here,
where each address is resolved through the reads Vista already has and the
answers are written into the surface's data model. **No number on screen is
ever rendered from model output**, because no number was ever in the message.

Why that is worth a module of its own rather than a flag on the renderer:

* **It is checkable.** A test can assert that the composed message contains
  none of the values the bound model holds, which is a mechanical statement of
  the rule rather than a hope about a prompt.
* **A wrong widget stays harmless.** A mis-chosen component shows the right
  numbers for the wrong question, which a reader spots at once. A component
  the model filled in itself would show the wrong numbers for the right
  question, which nobody can spot.

Three things this module may not do, in the order they would be broken:

* **It adds no read.** Everything here goes through the six -- resolve, graph,
  search, content, log, live -- by way of :class:`~vista.core.resolver.Resolver`
  and :class:`~vista.core.gateway.Gateway`. A widget that wants a seventh is a
  widget whose question the record cannot answer.
* **It computes nothing.** What a read returned is what goes in the model,
  whole. No total, no rounding, no status decided here.
* **It does not take an address apart.** Addresses are parsed by
  :mod:`vista.core.address` and nowhere else, so what a part of an address
  *means* is knowledge this module does not hold and cannot drift on.

``live`` is the one read nothing is fetched for, and that is not an omission:
it is a subscription, not an answer. The binder writes the filter the renderer
should subscribe to and the renderer opens ``/api/live`` itself -- a server
that fetched a live tail once and stored it would be storing a moment and
calling it *now*.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable

from vista.core import catalog
from vista.core.address import AddressRefused, parse
from vista.core.gateway import Gateway, NotReachable
from vista.core.record import Record
from vista.core.resolver import Resolver

# --------------------------------------------------------------- the wire
#
# The A2UI messages the chat process emits. One key names the message, exactly
# as the protocol has it, so the renderer switches on a key rather than on a
# field called "type" that every other message in the estate also has.

CREATE_SURFACE = "createSurface"
UPDATE_COMPONENTS = "updateComponents"
UPDATE_DATA_MODEL = "updateDataModel"
DELETE_SURFACE = "deleteSurface"

#: The four agent-to-renderer messages the chat process may send. The two
#: function-call messages travel the other way -- the renderer asks the agent
#: to do something -- and so are not emitted here.
MESSAGES = (CREATE_SURFACE, UPDATE_COMPONENTS, UPDATE_DATA_MODEL, DELETE_SURFACE)


class BindingRefused(ValueError):
    """A message that cannot be bound, refused with the reason named.

    Raised rather than bound half-way, for the catalog's own reason: a surface
    that silently drops the one widget it could not fill is a screen answering
    a different question from the one asked.
    """


# ------------------------------------------------------------- the binders
#
# One function per component, because *which read answers this widget* is the
# binder's knowledge and not the catalog's: the catalog says a MetricChart
# binds through `resolve`, and how a MetricChart's `subject` narrows what
# resolve is asked is a fact about this file. Keeping it here means the catalog
# stays a document two different programs can read.


class Reads:
    """The six reads, as the binder reaches them. Nothing else is reachable.

    Deliberately a small object rather than the whole resolver: a binder that
    held the record could write to it, and the one thing this process must not
    do to Vista's record is write to it.
    """

    def __init__(self, record: Record, resolver: Resolver, gateway: Gateway) -> None:
        self._record = record
        self._resolver = resolver
        self._gateway = gateway

    def resolve(self, address: str) -> dict[str, Any]:
        return self._resolver.resolve(address)

    def graph(self, root: str, depth: int) -> dict[str, Any]:
        return self._resolver.lineage.graph(root, max(0, min(6, int(depth))))

    def search(self, query: str, *, limit: int = 50, kind: str | None = None):
        return self._resolver.search(query, limit=limit, kind=kind)

    def content(self, address: str) -> dict[str, Any]:
        """An artifact's bytes, or the owner's own sentence about why not.

        *Not reachable* is reported as a fact rather than raised away, because
        it is one: a filing whose project has moved is a different thing from
        an empty filing, and the widget says which.

        **The envelope is the shape the renderer already draws** -- the same
        ``{ok, status, body}`` the page reads ``/api/content`` through. Handing
        the bare answer over instead left ``ok`` undefined, and a widget asking
        an undefined question got the not-reachable branch for a filing that
        was perfectly reachable.
        """
        try:
            return {"ok": True, "status": 200,
                    "body": self._gateway.fetch(address).as_dict()}
        except NotReachable as exc:
            return {"ok": False, "status": 502,
                    "body": {"address": address, "reachable": False,
                             "why": str(exc)}}

    def log(self, **narrow: Any) -> list[dict[str, Any]]:
        limit = int(narrow.pop("limit", 200) or 200)
        events = self._record.read(0, limit=max(1, min(1000, limit)), **narrow)
        return [_event(e) for e in events]

    def refresh(self) -> None:
        self._resolver.refresh()

    @property
    def path(self) -> Any:
        """Which record these reads are over. For a start-up line, not for logic."""
        return self._record.path


Bind = Callable[[Reads, dict[str, Any]], dict[str, Any]]
BINDERS: dict[str, Bind] = {}


def binder(component: str) -> Callable[[Bind], Bind]:
    def register(fn: Bind) -> Bind:
        BINDERS[component] = fn
        return fn

    return register


def _thing(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    return {"thing": reads.resolve(str(props["address"]))}


for _name in ("Thing", "ToolCard"):
    BINDERS[_name] = _thing


def _artifact(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    """The thing, and whatever its owner will hand over of it.

    **A chart and a table of numbers are an artifact as well as a subject.**
    Binding only the resolve body left every drawn metric in the chat saying
    *waiting for Vista to bind this*, forever: the catalog declared `content`
    and nothing ever wrote it.
    """
    address = str(props["address"])
    return {"thing": reads.resolve(address), "content": reads.content(address)}


for _name in ("MetricChart", "MetricTable"):
    BINDERS[_name] = _artifact


@binder("ThingList")
def _thing_list(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    """Either the addresses the agent named, or what a search found.

    Both go through the same shape so the renderer has one list to draw: a
    second shape for 'the searched kind of list' would be a second component
    for one subject, which is how two components for one subject begin.
    """
    if props.get("addresses"):
        found = [reads.resolve(str(one)) for one in props["addresses"]]
        return {"things": found, "from": "addresses"}
    rows = reads.search(
        str(props.get("query") or ""),
        limit=50,
        kind=(str(props["kind"]) if props.get("kind") else None),
    )
    # One slot, whichever door the list came through. The catalog says
    # ``things``, and a second name for the searched case would make the widget
    # ask twice for one list.
    return {"things": rows, "from": "search",
            "query": str(props.get("query") or "")}


@binder("RunActivity")
def _run_activity(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    """One run: what it is, and every statement made under it, in order.

    ``live`` is honoured as a *subscription*, not as a fetch -- the renderer
    opens ``/api/live`` with this prefix and the bound slice is where it starts
    from, which is why a reconnect is a replay and not a gap.
    """
    address = str(props["address"])
    at = parse(address)
    prefix = f"vista:call/{at.parts[0]}"
    bound: dict[str, Any] = {
        "run": reads.resolve(address),
        "calls": reads.log(prefix=prefix, limit=400),
    }
    if props.get("live"):
        bound["follow"] = {"read": "live", "prefix": prefix}
    return bound


@binder("CallList")
def _call_list(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    """Every call of one tool, by the emitter's own two fields.

    A tool's calls share no address prefix with each other -- only ``server``
    and ``tool`` -- which is exactly the narrowing ``/api/log`` already takes.
    The binder may not assemble an address out of two field values to fake one.
    """
    at = parse(str(props["address"]))
    server, tool = at.parts
    return {
        "tool": reads.resolve(str(props["address"])),
        "calls": reads.log(said={"server": server, "tool": tool},
                           limit=int(props.get("limit") or 100)),
    }


@binder("ServerList")
def _server_list(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    """Every server, with the tools it declared nested under it.

    Two things this binder gets wrong the moment it is written carelessly, and
    both were shipped once:

    * **A server with no tools under it is not an inventory.** ``resolve``
      never sets ``tools``, so every server in the chat said *no tool declared*
      while the mcp page showed six. The grouping is on the emitter's own
      ``server`` field -- a field asked for by name, not an address taken
      apart.
    * **A bound row is not a resolve body.** Handing the whole answer over
      meant the address arrived under the key ``identity``, and the one widget
      that draws both sides linked every server to ``#/thing/undefined``. The
      catalog owns the slot name; this function and ``BOUND_HERE.ServerList``
      in ``core.js`` own what is inside it, and they are written key for key
      the same. ``tests/compositions_check.mjs`` fails when they diverge.

    A server the record holds no address for keeps the name its emitter
    stated, under ``name``: the widget heads the panel with that word rather
    than with an address nobody minted.
    """
    rows: dict[str, dict[str, Any]] = {}

    def at(name: str) -> dict[str, Any]:
        return rows.setdefault(name, {"address": None, "name": name,
                                      "title": None, "status": None,
                                      "at": None, "tools": []})

    def said_by(about: dict[str, Any]) -> dict[str, Any]:
        return (about.get("attributes") or {}).get("values", {}) or {}

    for about in (reads.resolve(row["address"])
                  for row in reads.search("", limit=200, kind="server")):
        named = said_by(about).get("server") or about.get("identity")
        at(str(named)).update({
            "address": about.get("identity"),
            "title": about.get("title"),
            "status": about.get("status"),
            "at": about.get("at"),
        })

    for about in (reads.resolve(row["address"])
                  for row in reads.search("", limit=500, kind="tool")):
        named = said_by(about).get("server")
        if not named:
            continue
        at(str(named))["tools"].append({
            "address": about.get("identity"),
            "title": about.get("title"),
            "status": about.get("status"),
            "calls": about.get("calls"),
            "at": about.get("at"),
        })

    return {"servers": list(rows.values())}


@binder("FilingSection")
def _filing_section(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    address = str(props["address"])
    return {"section": reads.resolve(address), "content": reads.content(address)}


@binder("Lineage")
def _lineage(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    address = str(props["address"])
    return {
        "root": reads.resolve(address),
        "graph": reads.graph(address, int(props.get("depth") or 1)),
    }


@binder("Statements")
def _statements(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    narrow: dict[str, Any] = {"limit": int(props.get("limit") or 200)}
    if props.get("address"):
        narrow["subject"] = str(props["address"])
    if props.get("source"):
        narrow["source"] = str(props["source"])
    if props.get("prefix"):
        # **The start of an address is a question a reader actually asks.**
        # `/api/log` has always taken a prefix; narrowing only by an exact
        # subject meant "everything about this run" could not be asked for.
        narrow["prefix"] = str(props["prefix"])
    return {"statements": reads.log(**narrow)}


@binder("LiveTail")
def _live_tail(reads: Reads, props: dict[str, Any]) -> dict[str, Any]:
    """A filter, not an answer. The renderer subscribes; the binder does not.

    Fetching a live tail server-side would mean storing one moment and calling
    it *now*, which is the one thing a live widget may not be.
    """
    address = props.get("address")
    follow: dict[str, Any] = {"read": "live"}
    if address:
        follow["prefix"] = parse(str(address)).prefix
        follow["address"] = str(address)
    return {"follow": follow}


# Containers and commentary bind nothing, and saying so explicitly is the
# point: a component with no binder would otherwise be indistinguishable from
# a component whose binder nobody wrote.
BINDERS["Column"] = lambda reads, props: {}
BINDERS["Row"] = lambda reads, props: {}
BINDERS["Note"] = lambda reads, props: {}


# ------------------------------------------------------------- the binder


class Binder:
    """Resolve every address in a composed surface and fill its data model."""

    def __init__(self, record: Record, resolver: Resolver, gateway: Gateway) -> None:
        self.reads = Reads(record, resolver, gateway)

    def bind(
        self, messages: Iterable[dict[str, Any]], *, refresh: bool = True
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The messages as they go to the renderer, and the model Vista filled.

        The messages come back **unchanged** apart from the appended
        ``updateDataModel``: the agent's own composition is what is stored and
        replayed, so a binder that edited it would make history a thing the
        server wrote. The data model is keyed by component id, which is what
        keeps structure and data separate -- and separable is what let the
        binding happen here at all.
        """
        if refresh:
            self.reads.refresh()
        out: list[dict[str, Any]] = []
        model: dict[str, Any] = {}
        for message in messages:
            out.append(message)
            if UPDATE_COMPONENTS not in message:
                continue
            body = message[UPDATE_COMPONENTS]
            surface = body.get("surfaceId")
            for component in body.get("components", []):
                bound = self.bind_one(component)
                if bound:
                    model[str(component["id"])] = bound
            out.append({UPDATE_DATA_MODEL: {
                "surfaceId": surface,
                "path": "/",
                "contents": {
                    str(c["id"]): model[str(c["id"])]
                    for c in body.get("components", [])
                    if str(c["id"]) in model
                },
            }})
        return out, model

    def bind_one(self, component: dict[str, Any]) -> dict[str, Any]:
        """One component's values, fetched, with where they came from recorded.

        Every bound entry carries ``bound_by`` naming the reads it went
        through. That is not telemetry: it is the sentence a reader is owed
        when they ask *where did this number come from*, and it is what the
        test that proves the model came from the record reads.
        """
        name = str(component.get("component") or "")
        props = dict(component.get("properties") or {})
        catalog.check(name, props)  # the catalog's own refusal, verbatim
        entry = catalog.CATALOG[name]

        for prop, spec in entry["properties"].items():
            if prop not in props:
                continue
            kinds = spec.get("of_kind")
            for address in _addresses(spec["type"], props[prop]):
                try:
                    at = parse(address)
                except AddressRefused as exc:
                    raise BindingRefused(
                        f"{name}.{prop} is not an address Vista can read: {exc}"
                    ) from exc
                if kinds and at.kind not in kinds:
                    raise BindingRefused(
                        f"{name}.{prop} takes an address of kind "
                        f"{', '.join(kinds)}; {address} is a {at.kind}"
                    )

        bind = BINDERS.get(name)
        if bind is None:
            raise BindingRefused(
                f"Vista advertises {name} and has no binder for it; "
                "a component whose values nobody can fetch may not be drawn"
            )
        bound = bind(self.reads, props)
        if not bound:
            return {}
        bound["bound_by"] = list(entry["reads"])
        return bound


def _addresses(kind: str, value: Any) -> list[str]:
    """The addresses a property holds, whether it holds one or a list."""
    if kind == "address":
        return [str(value)]
    if kind == "addresses":
        return [str(one) for one in (value or [])]
    return []


def _event(event: Any) -> dict[str, Any]:
    """One record event as JSON, with the two clocks kept apart.

    The same shape ``/api/log`` serves, deliberately: the renderer draws one
    event shape whether it arrived through a read or through a bound model.
    """
    return {
        "seq": event.seq,
        "at": event.at,
        "source": event.source,
        "subject": str(event.subject),
        "kind": event.kind,
        "fields": event.fields,
        "relations": [{"edge": e, "address": a} for e, a in event.relations],
    }
