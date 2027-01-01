"""Lineage: what is connected to what, as addresses rather than labels.

The fold that answers the author's second question. Two things are kept:

* a **node index** -- every address the record has heard of, with what kind of
  thing it is and the words its own source used for it. A graph of bare strings
  is unreadable; a graph of nodes Vista invented names for is a lie.
* the **edges**, which are not folded at all: they already live beside the
  events that stated them, indexed both ways, so a walk is a query. That is
  also what makes this projection free to throw away.

A walk is always **bounded by a root and a depth**. The whole graph is never
materialised: a project with ten years of filings has a graph no screen can
draw and no reader can read, and an unbounded query is how a read surface
quietly becomes a dump.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from vista.core.address import parse
from vista.core.projections import Projection
from vista.core.record import Event


@dataclass
class Node:
    """One thing in the graph, named in its own source's words."""

    address: str
    kind: str
    owner: str
    source: str | None = None
    #: The last words its source used about it, for a label on a node.
    fields: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "kind": self.kind,
            "owner": self.owner,
            "source": self.source,
            "fields": dict(self.fields),
        }


class Lineage(Projection):
    """The graph around one address, walked to a depth."""

    def clear(self) -> None:
        self.nodes: dict[str, Node] = {}

    def apply(self, event: Event) -> None:
        address = str(event.subject)
        at = parse(address)
        node = self.nodes.get(address)
        if node is None:
            node = self.nodes[address] = Node(address, at.kind, at.owner)
        node.source = event.source
        if event.fields:
            node.fields = dict(event.fields)
        # The other end of a relation is a thing too, even if nobody has made a
        # statement about it yet. A half-edge is a bug, not a state, so the far
        # node exists the moment the edge does.
        for _, dst in event.relations:
            if str(dst) not in self.nodes:
                far = parse(str(dst))
                self.nodes[str(dst)] = Node(str(dst), far.kind, far.owner)

    # -- reading it --------------------------------------------------------

    def node(self, address: str) -> Node | None:
        return self.nodes.get(str(address))

    def graph(self, root: str, depth: int = 1) -> dict[str, Any]:
        """Nodes and edges within ``depth`` hops of ``root``, both directions.

        Both directions on purpose: a table is asked what feeds it as often as
        what it feeds, and a one-way walk makes half the graph unreachable from
        anywhere a reader starts.
        """
        root = str(root)
        depth = max(0, int(depth))
        seen = {root}
        edges: list[dict[str, str]] = []
        frontier = [root]
        for _ in range(depth):
            following = []
            for address in frontier:
                for edge, dst in self.record.relations_of(address):
                    edges.append({"src": address, "edge": edge, "dst": dst})
                    if dst not in seen:
                        seen.add(dst)
                        following.append(dst)
                for edge, src in self.record.relations_to(address):
                    edges.append({"src": src, "edge": edge, "dst": address})
                    if src not in seen:
                        seen.add(src)
                        following.append(src)
            frontier = following
            if not frontier:
                break

        # "Truncated" must mean *there is more out there*, not *the walk used
        # its whole depth*. A frontier whose neighbours are all already drawn
        # is a complete picture, and saying otherwise teaches a reader to
        # distrust a graph that is in fact whole.
        beyond = any(
            far not in seen
            for address in frontier
            for _, far in (self.record.relations_of(address)
                           + self.record.relations_to(address))
        )

        unique: dict[tuple[str, str, str], dict[str, str]] = {}
        for e in edges:
            unique.setdefault((e["src"], e["edge"], e["dst"]), e)
        return {
            "root": root,
            "depth": depth,
            "nodes": [self._node_dict(a) for a in seen],
            "edges": list(unique.values()),
            "truncated": beyond,
        }

    def _node_dict(self, address: str) -> dict[str, Any]:
        node = self.nodes.get(address)
        if node is not None:
            return node.as_dict()
        # An address nobody has stated a fact about yet, reached across an
        # edge. It is named, and nothing more is claimed about it.
        at = parse(address)
        return {
            "address": address,
            "kind": at.kind,
            "owner": at.owner,
            "source": None,
            "fields": {},
        }

    #: Which way a stored edge points when the graph is read as a STORY.
    #: Four of the six already run forwards; two are stated backwards because
    #: that is how their owner says them -- a metric is *keyed by* the filing
    #: it came from, and a call *read* the table that existed before it. The
    #: map is here, once, rather than in a page: deciding the direction of the
    #: research chain is a reading of the record, and readings belong to folds.
    STORY_FORWARD = {
        "produces": True,   # a definition produces a table
        "feeds": True,      # a table feeds the next table
        "produced": True,   # a call produced a chart or a result
        "ran": True,        # a run ran a call
        "keyed_by": False,  # a metric is keyed by its filing: filing first
        "read": False,      # a call read a table: the table was there first
    }

    def stages(self) -> dict[str, int]:
        """How far along the story each KIND sits, derived from stored edges.

        **Nobody states a stage and no page sorts one.** The order falls out of
        the relations the sources already wrote: company produces filing, that
        filing feeds a table, a definition produces the next table, a call read
        it, the call produced a chart. Ranking kinds rather than things is what
        makes the rail stable -- a hundred filings are one stage, not a
        hundred.

        Longest path from the sources, relaxed a bounded number of times, so a
        cycle (a table that feeds a table) settles instead of looping.
        """
        edges: set[tuple[str, str]] = set()
        for address, node in self.nodes.items():
            for edge, dst in self.record.relations_of(address):
                far = self.nodes.get(str(dst))
                if far is None or far.kind == node.kind:
                    continue
                forward = self.STORY_FORWARD.get(str(edge), True)
                edges.add((node.kind, far.kind) if forward else (far.kind, node.kind))

        # **Only kinds that stand on the chain get a rank.** A tool and a
        # server are declared and connected to nothing; ranking them 0 put the
        # machinery in the first lane of the research pipeline, which is the
        # inventory the author objected to. Absent from this answer means
        # "not a stage" -- and a thing with no stage belongs on the activity
        # screen, which is a reading of the record, not a page's opinion.
        ranks: dict[str, int] = {k: 0 for pair in edges for k in pair}

        for _ in range(len(ranks) + 1):
            moved = False
            for before, after in edges:
                if before in ranks and ranks.get(after, 0) < ranks[before] + 1:
                    ranks[after] = ranks[before] + 1
                    moved = True
            if not moved:
                break
        return ranks

    def depths(self) -> dict[str, int]:
        """How far along the story each THING sits, by the same arithmetic.

        **A list of tables is not an unordered list.** `raw.documents` is read
        before `normalized.facts`, which is read before `metrics.pe`, and a
        screen showing them alphabetically says the opposite of what the work
        does. :meth:`stages` already answers that question for KINDS; this
        answers it for the things themselves, over the very same stored edges,
        so nobody is stating an order and no page is inventing one. A thing
        standing on no edge is absent from this answer, exactly as a kind on
        no chain is absent from :meth:`stages` -- it has no position, and
        reporting 0 would put it first.
        """
        edges: set[tuple[str, str]] = set()
        for address, node in self.nodes.items():
            for edge, dst in self.record.relations_of(address):
                far = self.nodes.get(str(dst))
                if far is None or str(dst) == address:
                    continue
                forward = self.STORY_FORWARD.get(str(edge), True)
                edges.add((address, str(dst)) if forward else (str(dst), address))

        ranks: dict[str, int] = {a: 0 for pair in edges for a in pair}
        for _ in range(len(ranks) + 1):
            moved = False
            for before, after in edges:
                if before in ranks and ranks.get(after, 0) < ranks[before] + 1:
                    ranks[after] = ranks[before] + 1
                    moved = True
            if not moved:
                break
        return ranks

    def roots(self, kind: str | None = None) -> list[Node]:
        """Every node, optionally of one kind -- what a graph page opens with."""
        return [n for n in self.nodes.values() if kind is None or n.kind == kind]
