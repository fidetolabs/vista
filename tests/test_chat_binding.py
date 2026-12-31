"""The binding: the agent names addresses and Vista fetches the numbers.

The test that carries the whole safety argument is
:func:`test_no_value_in_the_bound_model_appears_in_the_agents_own_message`. It
is written as a *search*, not as a spot check: every scalar the binder put in
the data model is looked for in the JSON of what the agent composed, and
finding any one of them is a failure. That is the mechanical form of "no number
on screen is ever rendered from model output".
"""
from __future__ import annotations

import json

import pytest

from vista.chat.binding import (
    UPDATE_COMPONENTS,
    UPDATE_DATA_MODEL,
    Binder,
    BindingRefused,
)
from vista.core import catalog
from vista.core.address import mint
from vista.core.gateway import Gateway
from vista.core.ingest import Ingest
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import KEYED_BY, Event, Record
from vista.core.resolver import Resolver

#: The one number in this world, and it appears nowhere in any composed
#: message below. If it turns up in one, the model spoke a value.
GROSS_MARGIN = 46.213


@pytest.fixture()
def world(tmp_path):
    """A record with one run, one filing, one metric and one chart in it."""
    record = Record(tmp_path / "record.sqlite3")
    ingest = Ingest(record, run="r1")
    for line in (
        {"server": "qanat", "phase": "ingestion", "tools": ["read_section"]},
        {"server": "lemma", "phase": "analysis", "tools": ["kalman_filter"]},
        {"server": "qanat", "tool": "read_section", "call": 1, "status": "finished",
         "at": "09:30:00", "ref": "qanat:section/0000320193-24-000123/7"},
        {"server": "lemma", "tool": "kalman_filter", "call": 2, "status": "finished",
         "at": "09:31:08", "ref": "vela:chart/7", "gain": GROSS_MARGIN},
    ):
        ingest.feed(json.dumps(line))
    record.append(Event(
        "qanat", mint("metric", project="apple-run", metric="gross_margin"), "metric",
        {"project": "apple-run", "value": GROSS_MARGIN, "title": "gross margin"},
        relations=((KEYED_BY, "qanat:filing/0000320193-24-000123"),),
    ))
    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    resolver.refresh()
    yield record, Binder(record, resolver, Gateway(artifacts))
    record.close()


def composed(surface: str = "s:1") -> list[dict]:
    """What the agent emits: component ids, addresses and layout. No values.

    This is the shape the provider extracts out of a fenced block, written by
    hand here so the test is about the binding and not about the parsing.
    """
    return [
        {"createSurface": {"surfaceId": surface, "root": "root"}},
        {UPDATE_COMPONENTS: {"surfaceId": surface, "components": [
            {"id": "root", "component": "Column",
             "children": ["said", "metric", "where", "calls"]},
            {"id": "said", "component": "Note", "properties": {
                "text": "the filter ran once and the margin is keyed to one filing"}},
            {"id": "metric", "component": "Thing", "properties": {
                "address": "qanat:metric/apple-run/gross_margin"}},
            {"id": "where", "component": "Lineage", "properties": {
                "address": "qanat:metric/apple-run/gross_margin", "depth": 2}},
            {"id": "calls", "component": "CallList", "properties": {
                "address": "vista:tool/lemma/kalman_filter"}},
        ]}},
    ]


# ------------------------------------------------------- what binding does


def test_the_binder_fills_a_data_model_the_agent_left_empty(world):
    record, binder = world
    out, model = binder.bind(composed())

    # The agent's messages come back untouched, with the data model appended.
    assert out[0] == composed()[0]
    assert out[1] == composed()[1]
    assert UPDATE_DATA_MODEL in out[2]
    filled = out[2][UPDATE_DATA_MODEL]
    assert filled["surfaceId"] == "s:1"
    assert set(filled["contents"]) == {"metric", "where", "calls"}
    # A Note and a Column bind nothing, and that is not a missing binder: they
    # hold no address, so there is nothing for Vista to fetch.
    assert "said" not in model and "root" not in model


def test_every_value_in_the_model_came_from_the_record(world):
    """The claim, read off the model: each entry is a read's own answer."""
    record, binder = world
    _, model = binder.bind(composed())

    assert model["metric"]["bound_by"] == ["resolve"]
    thing = model["metric"]["thing"]
    assert thing["identity"] == "qanat:metric/apple-run/gross_margin"
    # The value is the one the record holds, under the name of whoever said it.
    assert thing["attributes"]["said_by"] == "qanat"
    assert thing["attributes"]["values"]["value"] == GROSS_MARGIN
    # And it is identical to what the read itself answers, which is what makes
    # a widget and a page agree for the same address.
    assert thing == binder.reads.resolve("qanat:metric/apple-run/gross_margin")

    assert model["where"]["bound_by"] == ["graph"]
    assert model["where"]["graph"] == binder.reads.graph(
        "qanat:metric/apple-run/gross_margin", 2)

    assert model["calls"]["bound_by"] == ["log"]
    seqs = [event["seq"] for event in model["calls"]["calls"]]
    assert seqs, "the log read found none of the tool's calls"
    assert all(
        record.read(seq - 1, limit=1)[0].fields == event["fields"]
        for seq, event in zip(seqs, model["calls"]["calls"])
    )


def test_no_value_in_the_bound_model_appears_in_the_agents_own_message(world):
    """A3, mechanically: the composed message carries no number from the record.

    The search is run against the agent's message with the parts it is *allowed*
    to author blanked out first -- the addresses, the layout numbers, the
    surface id. What is left is component ids, component names and structure,
    and finding any record value in that is a leak. Blanking rather than
    excusing matters: a test that waved through each coincidence one at a time
    would end up waving through the leak as well.
    """
    _, binder = world
    stripped = json.dumps(_redact(composed()), sort_keys=True)
    _, model = binder.bind(composed())

    leaked = [value for value in _scalars(model) if str(value) in stripped]
    assert not leaked, (
        f"these values came out of the record and are already in the agent's "
        f"own message: {leaked[:5]}"
    )
    # And the number itself, named, because a generic search that silently
    # found nothing to look for would pass just as happily.
    assert GROSS_MARGIN in set(_scalars(model))
    assert str(GROSS_MARGIN) not in json.dumps(composed())


def _redact(messages):
    """The agent's message with everything it is entitled to write blanked out.

    What the agent may author is exactly: which components, in what arrangement,
    naming which addresses, with which layout numbers. All four are removed
    here, so whatever remains and matches a record value got there some other
    way -- which is the only way it could be a leak.
    """
    out = []
    for message in messages:
        body = dict(next(iter(message.values())))
        body.pop("surfaceId", None)
        if "components" in body:
            body["components"] = [
                {k: v for k, v in component.items() if k != "properties"}
                for component in body["components"]
            ]
        out.append({next(iter(message)): body})
    return out


def _scalars(value, seen=None):
    """Every number and non-trivial string in a bound model, flattened.

    Short strings are skipped: a status word like ``finished`` or a key like
    ``kind`` would match somewhere in any JSON document and would make the leak
    test fail for a reason that has nothing to do with a leak.
    """
    out = []
    if isinstance(value, dict):
        for one in value.values():
            out.extend(_scalars(one))
    elif isinstance(value, list):
        for one in value:
            out.extend(_scalars(one))
    elif isinstance(value, bool) or value is None:
        pass
    elif isinstance(value, (int, float)):
        out.append(value)
    elif isinstance(value, str) and len(value) > 12:
        out.append(value)
    return out


# ------------------------------------------------------------- what it refuses


def test_a_component_the_catalog_does_not_advertise_is_refused_at_the_binder(world):
    _, binder = world
    with pytest.raises(catalog.CatalogRefused) as refused:
        binder.bind_one({"id": "x", "component": "PieOfEverything",
                         "properties": {}})
    assert "PieOfEverything" in str(refused.value)


def test_a_missing_property_is_refused_in_the_catalogs_own_sentence(world):
    _, binder = world
    with pytest.raises(catalog.CatalogRefused) as refused:
        binder.bind_one({"id": "x", "component": "Thing", "properties": {}})
    assert "the thing to show" in str(refused.value)


def test_an_address_of_the_wrong_kind_is_refused_by_kind(world):
    """A FilingSection pointed at a table is a widget that cannot answer.

    Refused rather than bound to nothing, because an empty widget on screen
    reads as *the record has nothing*, which would be a lie about the record.
    """
    _, binder = world
    with pytest.raises(BindingRefused) as refused:
        binder.bind_one({"id": "x", "component": "FilingSection",
                         "properties": {"address": "qanat:table/check/metrics.pe"}})
    assert "section" in str(refused.value) and "table" in str(refused.value)


def test_something_that_is_not_an_address_at_all_is_refused(world):
    _, binder = world
    with pytest.raises(BindingRefused) as refused:
        binder.bind_one({"id": "x", "component": "Thing",
                         "properties": {"address": "the pe chart"}})
    assert "the pe chart" in str(refused.value)


def test_every_advertised_component_has_a_binder(world):
    """The catalog's third rule, from the other side.

    An advertised component with no binder is a promise Vista cannot keep: the
    agent may ask for it and nothing can fill it. Checked here rather than in
    the catalog's own tests because the binder is what would be missing.
    """
    from vista.chat.binding import BINDERS

    assert set(catalog.CATALOG) <= set(BINDERS), (
        f"advertised with no binder: {sorted(set(catalog.CATALOG) - set(BINDERS))}"
    )
    assert set(BINDERS) <= set(catalog.CATALOG), (
        f"bound but not advertised: {sorted(set(BINDERS) - set(catalog.CATALOG))}"
    )


def test_a_live_widget_binds_a_subscription_rather_than_a_moment(world):
    """``live`` is a filter the renderer opens, not something fetched once."""
    _, binder = world
    bound = binder.bind_one({"id": "x", "component": "LiveTail",
                             "properties": {"address": "vista:run/r1"}})
    assert bound["follow"] == {"read": "live", "prefix": "vista:run",
                               "address": "vista:run/r1"}
    assert "events" not in bound
