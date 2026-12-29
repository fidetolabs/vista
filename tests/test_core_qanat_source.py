"""The Qanat source: the graph is Qanat's, read through Qanat, computed by nobody.

The shape is tested against a graph written by hand, and then against the
author's own project -- because a fake graph proves the mapping and only a real
one proves the reading.
"""
import json

import pytest

from vista.core.projections.lineage import Lineage
from vista.core.record import FEEDS, PRODUCES, Record
from vista.core.sources import qanat as source

GRAPH = {
    "project": "apple-run",
    "store": "duckdb:///apple.duckdb",
    "run_order": ["ingest_filings", "build_metrics"],
    "stages": [{"id": "raw", "kind": "ingestion"}, {"id": "marts", "kind": "transform"}],
    "health": {"tables": 2, "healthy": 2},
    "jobs": [
        {"id": "ingest_filings", "kind": "ingestion", "connector": "edgar",
         "from": [], "to": ["raw.filings"], "status": "ok",
         "last_execution": {"status": "ok", "rows": 12}},
        {"id": "build_metrics", "kind": "transform", "script": "transforms/m.py",
         "from": ["raw.filings"], "to": ["marts.metrics"], "status": "failed"},
    ],
    "tables": [
        {"ref": "raw.filings", "stage": "raw", "rows": 12, "producer": "ingest_filings",
         "status": "ok", "stale": False, "updated_at": "2026-12-28T10:00:00Z",
         "columns": [{"name": "accession", "type": "VARCHAR"}]},
        {"ref": "marts.metrics", "stage": "marts", "rows": 0, "producer": "build_metrics",
         "status": "failed", "stale": True, "updated_at": None, "columns": []},
    ],
    "edges": [{"from": "raw.filings", "to": "marts.metrics", "definition": "build_metrics"}],
}


@pytest.fixture()
def record(tmp_path):
    kept = Record(tmp_path / "record.sqlite3")
    yield kept
    kept.close()


def test_a_definition_produces_its_tables_and_a_table_feeds_the_next(record):
    source.record_project(record, "apple-run", read=lambda _: GRAPH)
    lineage = Lineage(record)
    lineage.refresh()

    around = lineage.graph("qanat:table/apple-run/raw.filings", depth=1)
    assert {(e["edge"], e["dst"]) for e in around["edges"]} == {
        (PRODUCES, "qanat:table/apple-run/raw.filings"),
        (FEEDS, "qanat:table/apple-run/marts.metrics"),
    }


def test_every_word_in_the_record_is_qanats_own(record):
    source.record_project(record, "apple-run", read=lambda _: GRAPH)

    (failed,) = record.read(subject="qanat:definition/apple-run/build_metrics")
    assert failed.kind == "failed"          # Qanat's status word, as the kind
    assert failed.fields["script"] == "transforms/m.py"

    (table,) = record.read(subject="qanat:table/apple-run/marts.metrics")
    assert table.fields["rows"] == 0        # Qanat said zero; that is a fact
    assert table.fields["stale"] is True
    assert table.fields["updated_at"] is None


def test_the_whole_project_is_one_addressable_thing(record):
    source.record_project(record, "apple-run", read=lambda _: GRAPH)
    (project,) = record.read(subject="qanat:project/apple-run")
    assert project.fields["stages"] == ["raw", "marts"]
    assert project.fields["run_order"] == ["ingest_filings", "build_metrics"]


def test_a_project_read_twice_is_two_readings_not_a_replacement(record):
    source.record_project(record, "apple-run", read=lambda _: GRAPH)
    first = record.count()
    source.record_project(record, "apple-run", read=lambda _: GRAPH)
    assert record.count() == first * 2
    assert len(record.read(subject="qanat:project/apple-run")) == 2


def test_a_graph_with_no_project_name_is_refused(record):
    with pytest.raises(ValueError):
        source.record_project(record, "nowhere", read=lambda _: {"tables": []})


def test_a_half_edge_is_skipped_rather_than_stored(record):
    """An edge with one end is a bug, not a state."""
    broken = dict(GRAPH, edges=[{"from": "raw.filings", "to": None}])
    source.record_project(record, "apple-run", read=lambda _: broken)
    assert record.relations_of("qanat:table/apple-run/raw.filings") == []


# ------------------------------------------------------- against the real one

QANAT_CHECK = "~/fidetolabs/qanat-check"


@pytest.mark.skipif(
    pytest.importorskip("qanat", reason="qanat is an optional extra") is None,
    reason="qanat is an optional extra",
)
def test_the_authors_own_project_reads_without_touching_the_run_log(record):
    """A6: a real project, read through Qanat's own code, with no change to Qanat."""
    import os

    path = os.path.expanduser(QANAT_CHECK)
    if not os.path.isdir(path):
        pytest.skip("qanat-check is not on this machine")

    written = source.record_project(record, path)
    assert written > 1, "a real project produced no graph"

    # The live MCP server holds the meta database. Reading lineage past it is
    # the point of this test: asking for a status would raise StoreBusy here.
    for event in record.read():
        assert "status" not in event.fields
        assert "last_execution" not in event.fields

    lineage = Lineage(record)
    lineage.refresh()
    tables = lineage.roots("table")
    definitions = lineage.roots("definition")
    assert definitions, "no definition came back"
    assert tables, "no table came back"
    # Every node is owned by Qanat and named with Qanat's own words.
    assert {n.owner for n in tables + definitions} == {"qanat"}


@pytest.mark.skipif(
    pytest.importorskip("qanat", reason="qanat is an optional extra") is None,
    reason="qanat is an optional extra",
)
def test_a_real_tables_rows_can_be_read_while_the_server_holds_the_log(record):
    """The author asked to read a Qanat table in Vista, and it is readable.

    The lock that blocks the run log does not block the data: the meta database
    his MCP server holds is a different file from the store the rows live in.
    This asserts that against his running server rather than reasoning about
    it, because the whole table fetcher rests on it.
    """
    import os

    from vista.core.address import parse
    from vista.core.gateway import Gateway
    from vista.core.projections.artifacts import Artifacts

    path = os.path.expanduser(QANAT_CHECK)
    if not os.path.isdir(path):
        pytest.skip("qanat-check is not on this machine")
    source.record_project(record, path)

    artifacts = Artifacts(record)
    artifacts.refresh()
    entry = artifacts.of("qanat:table/check/raw.documents")
    assert entry is not None, "a real table is not an artifact"
    assert entry.fields.get("project_path") == path, "nobody said where the project is"

    content = Gateway(artifacts).fetch("qanat:table/check/raw.documents")
    assert content.media == "rows"
    assert content.body["columns"], "a table with no columns came back"
    assert content.body["rows"], "a table Qanat counted rows for returned none"
    # A sample is not the table, and the two numbers stay apart.
    assert content.about["rows"] <= content.about["limit"]
    assert parse(content.address).kind == "table"
