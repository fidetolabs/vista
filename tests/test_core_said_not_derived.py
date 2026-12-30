"""Three holes the design had, and the shape that closed them.

Each of these was found by asking what the current design *cannot say*, which
is a better question than what it does say:

* a call could name **one** thing it made, because `ref` is a single string --
  so an agent that wrote a chart and a result had to drop one of them;
* the question *which algorithm made this number* took **two reads**, because
  the edge hangs off the definition and the page had to follow it;
* a page wanting one kind of thing asked for **everything** and threw the rest
  away, which the limit then truncated.
"""
from __future__ import annotations

import pytest

from vista.agentrun import LineRejected, read_line
from vista.core.ingest import agent_events, run_address
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import PRODUCED, READ, USED, Record
from vista.core.resolver import Resolver
from vista.core.sources import qanat as source


@pytest.fixture()
def record(tmp_path):
    made = Record(tmp_path / "record.sqlite3")
    yield made
    made.close()


def resolver_over(record: Record) -> Resolver:
    made = Resolver(record, Activity(record), Lineage(record), Artifacts(record))
    made.refresh()
    return made


# ------------------------------------------- a call may name all it made


def test_a_call_states_everything_it_made_not_just_the_last_one(record):
    """`ref` holds one string. A call that wrote two things had to pick one."""
    run, _ = run_address("day")
    events = agent_events({
        "server": "lemma", "tool": "kalman_filter", "call": 1, "status": "finished",
        "made": ["lemma:result/pe-kalman-1", "vela:chart/pe-smoothed"],
    }, run)
    for one in events:
        record.append(one)

    call = "vista:call/day/lemma/kalman_filter/1"
    stated = record.relations_of(call)
    assert (PRODUCED, "lemma:result/pe-kalman-1") in stated
    assert (PRODUCED, "vela:chart/pe-smoothed") in stated


def test_reading_is_not_making_even_in_the_same_list(record):
    """The kind decides the direction, because the emitter did not say."""
    run, _ = run_address("day")
    for one in agent_events({
        "server": "lemma", "tool": "theil_sen_fit", "call": 2, "status": "finished",
        "made": ["qanat:table/check/metrics.pe", "lemma:result/trend-2"],
    }, run):
        record.append(one)
    stated = record.relations_of("vista:call/day/lemma/theil_sen_fit/2")
    assert (READ, "qanat:table/check/metrics.pe") in stated
    assert (PRODUCED, "lemma:result/trend-2") in stated


def test_ref_still_works_and_is_not_said_twice(record):
    """Every emitter already written against `ref` keeps working."""
    run, _ = run_address("day")
    for one in agent_events({
        "server": "vela", "tool": "create_chart", "call": 3, "status": "finished",
        "ref": "vela:chart/pe", "made": ["vela:chart/pe"],
    }, run):
        record.append(one)
    stated = record.relations_of("vista:call/day/vela/create_chart/3")
    assert stated.count((PRODUCED, "vela:chart/pe")) == 1


@pytest.mark.parametrize("bad", ["vela:chart/pe", 7, [""], [None]])
def test_a_made_that_is_not_a_list_of_names_is_refused(bad):
    """Refused at the boundary: a dropped field draws a call that made nothing."""
    with pytest.raises(LineRejected):
        read_line({"server": "vela", "tool": "create_chart", "call": 1,
                   "status": "finished", "made": bad})


# ------------------------------- the algorithm arrives already followed


def test_which_algorithm_made_this_number_takes_one_read(record):
    graph = {
        "project": "check", "root": "/nowhere",
        "jobs": [{"id": "pe_smoothed", "kind": "transform",
                  "script": "transforms/pe_smoothed.py",
                  "algorithms": ["kalman_filter"],
                  "from": ["metrics.pe"], "to": ["metrics.pe_smoothed"]}],
        "tables": [{"ref": "metrics.pe_smoothed", "stage": "metrics"}],
        "edges": [],
    }
    source.record_project(record, "check", read=lambda _: graph)

    about = resolver_over(record).resolve("qanat:table/check/metrics.pe_smoothed")
    followed = [r for r in about["relations"] if r["edge"] == USED]
    assert len(followed) == 1, "the metric does not reach the algorithm"
    assert followed[0]["address"] == "vista:tool/lemma/kalman_filter"
    assert followed[0]["via"], "a followed edge must name what it came through"


def test_a_metric_made_by_sql_follows_nothing(record):
    graph = {
        "project": "check", "root": "/nowhere",
        "jobs": [{"id": "pe", "kind": "transform", "script": "transforms/pe.sql",
                  "algorithms": [], "from": ["raw.prices"], "to": ["metrics.pe"]}],
        "tables": [{"ref": "metrics.pe", "stage": "metrics"}],
        "edges": [],
    }
    source.record_project(record, "check", read=lambda _: graph)
    about = resolver_over(record).resolve("qanat:table/check/metrics.pe")
    assert [r for r in about["relations"] if r["edge"] == USED] == []


# ---------------------------------------------- asking for one kind only


def test_a_page_may_ask_for_one_kind_rather_than_sorting_the_book(record):
    run, _ = run_address("day")
    for one in agent_events({"server": "lemma", "tools": ["kalman_filter"]}, run):
        record.append(one)
    source.record_project(record, "check", read=lambda _: {
        "project": "check", "root": "/nowhere", "jobs": [],
        "tables": [{"ref": f"metrics.m{n}", "stage": "metrics"} for n in range(9)],
        "edges": [],
    })
    resolver = resolver_over(record)

    tables = resolver.search("", limit=50, kind="table")
    assert len(tables) == 9
    assert {one["kind"] for one in tables} == {"table"}

    # The point of asking: a tight limit now spends its rows on what was asked
    # for, instead of on whatever the record happened to list first.
    assert len(resolver.search("", limit=3, kind="table")) == 3
    assert resolver.search("", limit=50, kind="tool")[0]["kind"] == "tool"
    assert resolver.search("", limit=50, kind="nothing-like-this") == []
