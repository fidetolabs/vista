"""The catalog: every widget Vista can draw, and nothing else may be asked for.

**A catalog is a contract.** The agent composing a screen picks from this list
and may not invent an entry, may not fill one with numbers of its own, and may
not state a value in prose. Everything the chat is allowed to put in front of a
reader is here, which is the whole of the safety argument made mechanical:
a component names an **address**, and the values behind that address are read by
Vista, server-side, after the agent has finished composing. No number on screen
is ever rendered from model output.

Three rules hold this file honest, and each one is asserted by a test:

1. **An entry names the kind of address it takes, never the data it holds.**
   ``MetricChart`` takes an address of kind ``table``; ``FilingSection`` takes a
   ``section``. That is what makes the binding server-side possible at all, and
   it is why the agent's job is small enough for a model to get right.
2. **An entry binds through one of the six reads.** A widget that needs a
   seventh read is a widget whose question the record cannot answer, and the
   thing to question is the widget.
3. **An entry names the slots its values arrive in.** ``binds`` is the contract
   between the binder that fetches and the widget that draws: the binder writes
   ``contents[<component id>][<slot>]`` and the widget reads the same slot by
   name. Both sides assert against this list, because two halves of one product
   each inventing a key is how a screen comes back empty with nothing wrong in
   either half -- which is exactly what happened when they were built in
   parallel.

4. **An advertised component has a renderer.** A promise the catalog cannot
   keep is worse than a component nobody can ask for, so the pair is added in
   one change and the test walks both directions.

The catalog is served as a **static asset**, not as an endpoint. Vista has six
reads and a seventh is a design failure; this is a document describing the page
to itself, which is what ``core.js`` already is.
"""
from __future__ import annotations

import json
from typing import Any

from vista.core.address import KINDS

#: The reads a component may bind through -- the six, by the name of the route.
READS = ("resolve", "graph", "search", "content", "log", "live")

#: The four messages an agent may send a surface. The name is the single key of
#: the message object rather than a ``type`` field, which is the one shape both
#: halves of this product agreed to after each had written its own.
MESSAGES = ("createSurface", "updateComponents", "updateDataModel", "deleteSurface")

#: Property types a component may declare. Deliberately few: a property is an
#: address, a word, a number, a flag or a list of addresses, and anything that
#: wants more structure wants to be its own component.
TYPES = ("address", "text", "number", "flag", "addresses", "fields")


def _p(kind: str, says: str, *, required: bool = True,
       of: tuple[str, ...] | None = None) -> dict[str, Any]:
    """One property: its type, what it means, and the address kinds it accepts."""
    out: dict[str, Any] = {"type": kind, "says": says, "required": required}
    if of is not None:
        out["of_kind"] = list(of)
    return out


#: Every widget, the read behind it, and what it takes. The ``says`` lines are
#: written for the model that reads this catalog: it chooses with them, so they
#: describe *the question the widget answers*, never how it is drawn.
CATALOG: dict[str, dict[str, Any]] = {
    # ------------------------------------------------------------ containers
    "Column": {
        "says": "Several widgets stacked, top to bottom. The default arrangement.",
        "reads": [],
        "binds": [],
        "children": True,
        "properties": {},
    },
    "Row": {
        "says": "Two or three widgets side by side; stacks on a narrow screen.",
        "reads": [],
        "binds": [],
        "children": True,
        "properties": {},
    },
    # ----------------------------------------------------------- commentary
    "Note": {
        "says": (
            "The agent's own words. Commentary beside the evidence -- say what "
            "you looked at and what you make of it, and never a number: a value "
            "belongs in a widget that fetched it."
        ),
        "reads": [],
        "binds": [],
        "children": False,
        "properties": {"text": _p("text", "the sentence or two to show")},
    },
    # --------------------------------------------------------------- things
    "Thing": {
        "says": (
            "One thing as the record has it: what it is, what was last said "
            "about it, and what it is connected to. The answer to 'what is "
            "this address'."
        ),
        "reads": ["resolve"],
        "binds": ['thing'],
        "children": False,
        "properties": {
            "address": _p("address", "the thing to show"),
            "relations": _p("flag", "list what it is connected to", required=False),
        },
    },
    "ThingList": {
        "says": (
            "Several things as rows, each with its status and a way in. Use for "
            "'which filings', 'which tables', 'which tools'."
        ),
        "reads": ["resolve", "search"],
        "binds": ['things'],
        "children": False,
        "properties": {
            "addresses": _p("addresses", "the things to list", required=False),
            "query": _p("text", "or: text to search the record for", required=False),
            "kind": _p("text", "only things of this kind", required=False,
                       of=tuple(KINDS)),
        },
    },
    # ------------------------------------------------------- what an agent did
    "RunActivity": {
        "says": (
            "What one agent run did, in the order it did it: the calls, what "
            "each one said, and what it produced. The answer to 'what is it "
            "doing' and 'what did it do'."
        ),
        "reads": ["log", "live"],
        "binds": ['run', 'calls', 'follow'],
        "children": False,
        "properties": {
            "address": _p("address", "the run", of=("run",)),
            "live": _p("flag", "keep following it as it goes", required=False),
        },
    },
    "CallList": {
        "says": (
            "Every call of one tool, newest first, with what went in and what "
            "came back. The answer to 'what has this tool been asked'."
        ),
        "reads": ["log"],
        "binds": ['tool', 'calls'],
        "children": False,
        "properties": {
            "address": _p("address", "the tool", of=("tool",)),
            "limit": _p("number", "how many calls", required=False),
        },
    },
    "ToolCard": {
        "says": (
            "One tool as its server declared it: what it does, what it takes, "
            "and whether it can be run from here."
        ),
        "reads": ["resolve"],
        "binds": ['thing'],
        "children": False,
        "properties": {"address": _p("address", "the tool", of=("tool",))},
    },
    "ServerList": {
        "says": "Every MCP server the record has seen, and the tools each declared.",
        "reads": ["resolve"],
        "binds": ['servers'],
        "children": False,
        "properties": {},
    },
    # -------------------------------------------------------------- evidence
    "FilingSection": {
        "says": (
            "The text of one section of one filing, fetched from the tool that "
            "owns it. The answer to 'let me read it myself'."
        ),
        "reads": ["content"],
        "binds": ['section', 'content'],
        "children": False,
        "properties": {
            "address": _p("address", "the section", of=("section",)),
        },
    },
    "MetricChart": {
        "says": (
            "A metric drawn over time, by the tool that drew it. The answer to "
            "'what does it look like'."
        ),
        "reads": ["resolve"],
        "binds": ['thing', 'content'],
        "children": False,
        "properties": {
            "address": _p("address", "the table or metric holding the values, "
                          "or the chart an owner already drew",
                          of=("table", "metric", "chart")),
            "subject": _p("text", "one company, by its own identifier",
                          required=False),
        },
    },
    "MetricTable": {
        "says": (
            "A metric's values as rows -- date and number -- for reading exact "
            "figures rather than a shape."
        ),
        "reads": ["resolve"],
        "binds": ['thing', 'content'],
        "children": False,
        "properties": {
            "address": _p("address", "the table or metric", of=("table", "metric")),
            "subject": _p("text", "one company, by its own identifier",
                          required=False),
            "limit": _p("number", "how many rows", required=False),
        },
    },
    "Lineage": {
        "says": (
            "What feeds a thing and what it feeds, out to a chosen number of "
            "hops. The answer to 'where did this number come from'."
        ),
        "reads": ["graph"],
        "binds": ['root', 'graph'],
        "children": False,
        "properties": {
            "address": _p("address", "the thing at the centre"),
            "depth": _p("number", "how many hops out, 1 to 4", required=False),
        },
    },
    "Statements": {
        "says": (
            "Raw statements out of the record, for investigation: every field "
            "as the emitter wrote it. The last resort, not the first answer."
        ),
        "reads": ["log"],
        "binds": ['statements'],
        "children": False,
        "properties": {
            "address": _p("address", "only statements about this thing",
                          required=False),
            "source": _p("text", "only statements from this emitter",
                         required=False),
            "prefix": _p("text", "only statements about addresses starting "
                         "with this", required=False),
            "limit": _p("number", "how many statements", required=False),
        },
    },
    "LiveTail": {
        "says": (
            "The record as it arrives, filtered to one subject. Use when the "
            "question is about now rather than about what happened."
        ),
        "reads": ["live"],
        # **Two slots with two authors.** `follow` is a filter the binder
        # hands over; `events` is written by the shell, which owns the one
        # live connection, as they arrive. Nothing live is fetched
        # server-side -- a subscriber per widget would be a second account of
        # the same stream -- and declaring only `follow` left the widget
        # reading a slot the catalog did not admit existed.
        "binds": ['follow'],
        # Written by the SHELL, from the one live connection it owns, rather
        # than by the binder. Declared here so the slot exists in the contract
        # without implying Vista fetched it.
        "shell_binds": ['events'],
        "children": False,
        "properties": {
            "address": _p("address", "what to follow", required=False),
        },
    },
}


class CatalogRefused(ValueError):
    """A composition naming something the catalog does not advertise.

    Raised rather than rendered half-way: a surface that drops the one widget
    it could not place is a screen that silently answers a different question.
    """


def check(component: str, props: dict[str, Any]) -> None:
    """Hold one composed component against the contract, or refuse with why.

    The refusal sentences are written to be handed back to the agent verbatim:
    a model that is told *which* property it got wrong fixes it on the next
    message, and one that is told "invalid" guesses again.
    """
    entry = CATALOG.get(component)
    if entry is None:
        raise CatalogRefused(
            f"Vista has no widget called {component!r}; it has "
            f"{', '.join(sorted(CATALOG))}"
        )
    declared = entry["properties"]
    for name, spec in declared.items():
        if spec["required"] and name not in props:
            raise CatalogRefused(
                f"{component} needs {name!r} -- {spec['says']}"
            )
    for name in props:
        if name not in declared:
            raise CatalogRefused(
                f"{component} has no property {name!r}; it takes "
                f"{', '.join(sorted(declared)) or 'none'}"
            )


def as_json() -> str:
    """The catalog as the asset the page and the agent both read.

    One document, so the renderer and the model can never be looking at two
    different lists of what exists.
    """
    return json.dumps({"catalog": CATALOG, "reads": list(READS),
                       "messages": list(MESSAGES), "kinds": sorted(KINDS)},
                      indent=1, ensure_ascii=False)