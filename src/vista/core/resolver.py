"""The resolver: one address in, one shape out, whatever kind of thing it names.

Give it an address and it answers everything Vista knows about that one thing,
in the *same five keys* whether it is a tool call, a filing, a table or a chart.
That sameness is not tidiness -- it is the mechanism behind the author's UX
rule. One shape means **one renderer**: a reader's component draws identity,
status, attributes and a list of clickable relations, and it works for every
kind because every kind comes back looking alike. There is no second component
to build for the second page, and so none to disagree with the first.

The relations are the working part. They come back as **addresses**, so a
client that has never heard of Qanat or Lemma can walk from a call to the
filing it read and the chart it produced. A link is a fact in the record; this
is where that fact is handed over.

What it may not do, in order of how easily it would be broken:

* **It computes nothing.** It reads the three projections and the record's own
  relation tables. No status is decided here, no total counted, no duration
  taken.
* **It starts nothing and fetches nothing.** Content is the gateway's job and
  happens only when a reader asks for it; resolving a chart tells you the chart
  is openable, not what it looks like.
* **An address it does not know answers `known: false` with the address echoed
  back** -- not an error, not a guess, and not a blank row that reads like a
  thing which exists and is empty.
"""
from __future__ import annotations

from typing import Any

from vista.core.address import AddressRefused, parse
from vista.core.projections.activity import Activity
from vista.core.gateway import FETCHERS
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import USED, Record


class Resolver:
    """One door onto the three projections."""

    def __init__(
        self,
        record: Record,
        activity: Activity,
        lineage: Lineage,
        artifacts: Artifacts,
    ) -> None:
        self.record = record
        self.activity = activity
        self.lineage = lineage
        self.artifacts = artifacts

    def refresh(self) -> dict[str, int]:
        """Fold anything new into all three. The only thing with side effects."""
        return {
            "activity": self.activity.refresh(),
            "lineage": self.lineage.refresh(),
            "artifacts": self.artifacts.refresh(),
        }

    # ------------------------------------------------------------- resolve

    def resolve(self, address: str) -> dict[str, Any]:
        """Everything known about one thing, in the one shape."""
        try:
            at = parse(str(address))
        except AddressRefused as exc:
            return {
                "identity": str(address),
                "known": False,
                "why": str(exc),
                "status": None,
                "attributes": {},
                "relations": [],
                "artifact": None,
            }

        key = str(at)
        row = self.activity.of(key)
        node = self.lineage.node(key)
        entry = self.artifacts.of(key)
        known = bool(row or node or entry or self.record.relations_of(key)
                     or self.record.relations_to(key))

        answer: dict[str, Any] = {
            "identity": key,
            "kind": at.kind,
            "owner": at.owner,
            "known": known,
            # The status is the source's own word, or None where nobody has
            # said anything about this thing yet.
            "status": row.status if row else None,
            # The sentence its owner wrote for it, and where it sits on the
            # research chain. Both are answers, not decorations: the page may
            # not build a label out of an address, and may not sort kinds into
            # an order of its own.
            "title": (row.fields.get("title") if row else None)
                     or (node.fields.get("title") if node else None),
            "stage": self.lineage.stages().get(at.kind),
            "source": (row.source if row else None) or (node.source if node else None),
            "at": row.at if row else None,
            "attributes": self._attributes(row, node, entry),
            "relations": self.relations(key),
            "artifact": self._artifact(entry),
        }
        if row is not None and row.elapsed is not None:
            answer["elapsed"] = row.elapsed
            answer["elapsed_by"] = row.elapsed_by
        if row is not None:
            answer["reports"] = row.reports
            answer["calls"] = row.calls
        return answer

    def relations(self, address: str) -> list[dict[str, Any]]:
        """``edge``, ``address``, ``direction`` and ``kind`` -- a clickable row each.

        Both directions, because a reader arrives from either end: a chart is
        asked what produced it as often as a call is asked what it produced.
        """
        out: list[dict[str, Any]] = []
        for edge, dst in self.record.relations_of(str(address)):
            out.append({"edge": edge, "address": dst, "direction": "out",
                        "kind": parse(dst).kind, "title": self._title(dst)})
        for edge, src in self.record.relations_to(str(address)):
            out.append({"edge": edge, "address": src, "direction": "in",
                        "kind": parse(src).kind, "title": self._title(src)})
        return out + self._through(str(address), out)

    def _through(
        self, address: str, direct: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """What the thing that made this one used to make it.

        An algorithm is stated by the **definition** that imported it, so a
        metric is one relation short of the question a reader actually asks:
        *which algorithm made this number?* The page may not walk the graph to
        find out -- it would do a second read, and the next page would do a
        third -- so the resolver follows that one hop and marks what it found
        with ``via``, naming the thing it came through. Nothing is derived: both
        edges were stated, by the source, out of the transform's own script.
        """
        reached: list[dict[str, Any]] = []
        seen = {(one["edge"], one["address"]) for one in direct}
        makers = [one for one in direct
                  if one["direction"] == "in" and one["kind"] == "definition"]
        for maker in makers:
            for edge, dst in self.record.relations_of(maker["address"]):
                if edge != USED or (edge, dst) in seen:
                    continue
                seen.add((edge, dst))
                reached.append({
                    "edge": edge, "address": dst, "direction": "out",
                    "kind": parse(dst).kind, "title": self._title(dst),
                    "via": maker["title"] or maker["address"],
                })
        return reached

    def _title(self, address: str) -> str | None:
        """The sentence its owner wrote for it, if anybody wrote one.

        A relation row that says only `qanat:filing/0000320193-26-000020` makes
        a reader parse an accession number; one that says `Apple Inc. · 10-Q ·
        period ending 2026-06-27` does not. The title travels WITH the relation
        because the page may not look one up and may not build one.
        """
        row = self.activity.of(str(address))
        if row is not None and row.fields.get("title"):
            return str(row.fields["title"])
        node = self.lineage.node(str(address))
        if node is not None and node.fields.get("title"):
            return str(node.fields["title"])
        return None

    # ------------------------------------------------------------- search

    def search(
        self, query: str, *, limit: int = 50, kind: str | None = None
    ) -> list[dict[str, Any]]:
        """Addresses whose text contains ``query``. Addresses, not rows.

        A search that returned rows would be a seventh read wearing a sixth
        read's name; returning addresses means the caller resolves what it
        picked through the same door as everything else.

        **An empty query is every address**, bounded by ``limit``. That is what
        lets a page list what exists without knowing any owner's name -- a page
        that had to ask for ``qanat:`` to find projects would be a page that
        needs editing when a fourth source arrives.

        ``openable`` rides along because it is a property of the address, not a
        row of content: it says whether :mod:`vista.core.gateway` has something
        to fetch, so a reader is never offered a door that opens onto nothing.

        ``kind`` exists for scale, not for convenience. A page that wants the
        companies was asking for nine hundred addresses and throwing away the
        other eight hundred, which works on one project and falls over on a
        real book -- and the limit then silently truncated the very kind the
        page wanted. Filtering is still not a seventh read: the same read
        answers, with fewer rows.
        """
        needle = str(query).strip().lower()
        want = str(kind).strip() if kind else None
        stages = self.lineage.stages()
        # Where each THING stands among the things of its own kind, by the
        # edges the sources wrote. A list of tables in alphabetical order says
        # the opposite of what the pipeline does.
        depths = self.lineage.depths()
        found: list[dict[str, Any]] = []
        for address in self.record.subjects():
            if needle and needle not in address.lower():
                continue
            at = parse(address)
            if want and at.kind != want:
                continue
            node = self.activity.of(address)
            found.append({
                "address": address,
                "kind": at.kind,
                "owner": at.owner,
                "openable": at.kind in FETCHERS and self.artifacts.of(address) is not None,
                # A sentence and a position on the rail, so a list can be read
                # and placed from ONE read. Both are the owner's or the fold's
                # own answer; a thing nobody titled reports no title, and the
                # page shows the address rather than an invented phrase.
                "title": (node.fields.get("title") if node else None),
                "stage": stages.get(at.kind),
                "after": depths.get(address),
            })
            if len(found) >= limit:
                break
        return found

    # ------------------------------------------------------------- private

    @staticmethod
    def _attributes(row: Any, node: Any, entry: Any) -> dict[str, Any]:
        """The source's own words, with whose words they are kept beside them."""
        if row is not None and row.fields:
            return {"said_by": row.source, "values": dict(row.fields)}
        if node is not None and node.fields:
            return {"said_by": node.source, "values": dict(node.fields)}
        if entry is not None and entry.fields:
            return {"said_by": entry.owner, "values": dict(entry.fields)}
        return {}

    @staticmethod
    def _artifact(entry: Any) -> dict[str, Any] | None:
        """What is known about a thing's content, including whether it opens.

        **Having an owner is not the same as being openable**, and conflating
        the two offered readers a door onto nothing: a table's owner is Qanat,
        but Vista has no way to ask Qanat for a table's contents, so every
        table page showed `not reachable` where its content should be. A thing
        is openable when a fetcher exists for its kind -- the gateway's own
        registry, read as the capability list it is.
        """
        if entry is None:
            return None
        return {"owner": entry.owner, "kind": entry.kind,
                "openable": entry.kind in FETCHERS,
                "mentioned_by": list(entry.mentioned_by)}
