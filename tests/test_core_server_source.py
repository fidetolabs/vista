"""The algorithm explains itself, or nobody does.

A run says ``kalman_filter`` was called and that it finished. It does not say
what a Kalman filter is, and *see how the algorithm works* was one of the three
things these pages exist for. The explanation is already written -- in the
tool's own description and parameter schema -- so the only question is whether
Vista records the owner's words or invents its own. These tests hold it to the
former.
"""
from __future__ import annotations

import pytest

from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import Record
from vista.core.resolver import Resolver
from vista.core.sources import servers as source


class FakeTool:
    def __init__(self, name, description=None, schema=None):
        self.name = name
        self.description = description
        self.inputSchema = schema or {}


class FakeServer:
    def __init__(self, tools):
        self._tools = tools

    def list_tools(self):
        return list(self._tools)


@pytest.fixture()
def record(tmp_path):
    made = Record(tmp_path / "record.sqlite3")
    yield made
    made.close()


def test_a_tool_is_recorded_in_the_words_whoever_wrote_it_used():
    tools = source.read_tools(FakeServer([
        FakeTool("kalman_filter", "Estimate a scalar hidden state.", {
            "properties": {
                "observations": {"type": "array", "description": "the series"},
                "transition": {"type": "number"},
            },
            "required": ["observations"],
        }),
    ]))
    assert tools == [{
        "name": "kalman_filter",
        "description": "Estimate a scalar hidden state.",
        "parameters": [
            {"name": "observations", "type": "array", "required": True,
             "description": "the series"},
            {"name": "transition", "type": "number", "required": False},
        ],
    }]


def test_an_undocumented_tool_is_not_documented_as_nothing():
    """Absent and *reported as empty* are different facts about a tool."""
    tools = source.read_tools(FakeServer([FakeTool("mystery")]))
    assert tools == [{"name": "mystery"}]
    assert "description" not in tools[0]


def test_a_union_type_is_reported_as_the_schema_stated_it():
    tools = source.read_tools(FakeServer([
        FakeTool("f", None, {"properties": {"x": {"anyOf": [
            {"type": "number"}, {"type": "null"}]}}}),
    ]))
    assert tools[0]["parameters"][0]["type"] == "number or null"


def test_a_tool_declared_here_is_the_same_thing_a_call_names(record):
    """The join that makes the page work: one address, two sources.

    A declaration read from the server and a call reported by a run must land
    on the SAME address, or a reader clicking a call reaches a page that has
    never heard of the algorithm it just watched run.
    """
    source.record_tools(record, "lemma", FakeServer([
        FakeTool("kalman_filter", "Estimate a scalar hidden state."),
    ]))
    resolver = Resolver(record, Activity(record), Lineage(record), Artifacts(record))
    resolver.refresh()

    answer = resolver.resolve("vista:tool/lemma/kalman_filter")
    assert answer["known"] is True
    assert answer["attributes"]["values"]["description"] == "Estimate a scalar hidden state."
    assert answer["attributes"]["said_by"] == "lemma"


def test_a_later_statement_does_not_erase_what_another_source_said(record):
    """The bug the author found: a tool page with no algorithm on it.

    Lemma says what `kalman_filter` IS; the run says which phase it ran in.
    Both are statements about one address, and a fold that keeps the latest
    DICT lets whichever spoke last erase the other. Latest value per key.
    """
    from vista.core.ingest import Ingest

    source.record_tools(record, "lemma", FakeServer([
        FakeTool("kalman_filter", "Estimate a scalar hidden state."),
    ]))
    Ingest(record, run="r1").feed(
        '{"server": "lemma", "phase": "analysis", "tools": ["kalman_filter"]}'
    )

    resolver = Resolver(record, Activity(record), Lineage(record), Artifacts(record))
    resolver.refresh()
    said = resolver.resolve("vista:tool/lemma/kalman_filter")["attributes"]["values"]
    assert said["phase"] == "analysis"
    assert said["description"] == "Estimate a scalar hidden state."


@pytest.mark.skipif(
    pytest.importorskip("lemma", reason="lemma is not installed here") is None,
    reason="lemma is not installed here",
)
def test_lemmas_real_tools_describe_themselves(record):
    """Against Lemma itself, because a fake server cannot prove the shape."""
    from lemma.server import mcp

    written = source.record_tools(record, "lemma", mcp)
    assert written > 5, "lemma declared almost nothing"

    described = [
        event for event in record.read()
        if event.subject == "vista:tool/lemma/kalman_filter"
    ]
    assert described, "kalman_filter is not in the record"
    fields = described[0].fields
    assert "hidden state" in fields["description"]
    names = {p["name"] for p in fields["parameters"]}
    assert {"observations", "process_variance", "measurement_variance"} <= names
    assert all("type" in p and "required" in p for p in fields["parameters"])
