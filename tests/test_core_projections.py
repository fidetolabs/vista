"""The projections: derived, rebuildable, and owning no fact of their own.

The property every test here circles is the one that makes the whole design
checkable: delete all three, fold the record again, and the answers come back
identical. A rebuild that differs means state is being kept outside the record.
"""
import json

import pytest

from vista.core.address import mint
from vista.core.gateway import Gateway, NotReachable
from vista.core.ingest import Ingest
from vista.core.projections import rebuild_all
from vista.core.projections.activity import IDLE, Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import FEEDS, PRODUCED, PRODUCES, READ, Event, Record


@pytest.fixture()
def record(tmp_path):
    kept = Record(tmp_path / "record.sqlite3")
    yield kept
    kept.close()


@pytest.fixture()
def run(record):
    """One small real run: a declaration, two calls, a chart and a filing."""
    ingest = Ingest(record, run="r1")
    for line in (
        {"server": "lemma", "phase": "analysis",
         "tools": ["kalman_filter", "pca_project"]},
        {"server": "vela", "phase": "charts", "tools": ["create_chart"]},
        {"server": "lemma", "tool": "kalman_filter", "call": 1,
         "status": "running", "at": "09:31:02", "progress": 0.4},
        {"server": "lemma", "tool": "kalman_filter", "call": 1,
         "status": "finished", "at": "09:31:08", "ref": "vela:chart/7"},
        {"server": "qanat", "tool": "read_section", "call": 2, "status": "failed",
         "at": "09:31:10", "error": "StoreBusy: another process holds apple-run's log",
         "ref": "qanat:section/0000320193-24-000123/7"},
    ):
        ingest.feed(json.dumps(line))
    return ingest


# ------------------------------------------------------------- the fold itself


def test_a_projection_resumes_rather_than_refolding(record, run):
    activity = Activity(record)
    first = activity.refresh()
    assert first == record.count()
    assert activity.refresh() == 0, "a refresh refolded events it had already seen"
    assert activity.behind() == 0


def test_the_record_is_the_only_state(record, run):
    """A3: delete every projection, rebuild, and get the same answers back."""
    activity, lineage, artifacts = Activity(record), Lineage(record), Artifacts(record)
    for p in (activity, lineage, artifacts):
        p.refresh()

    before = (
        {a: r.as_dict() for a, r in activity.rows.items()},
        lineage.graph("vista:call/r1/lemma/kalman_filter/1", depth=2),
        {a: e.as_dict() for a, e in artifacts.index.items()},
    )
    folded = rebuild_all(activity, lineage, artifacts)
    after = (
        {a: r.as_dict() for a, r in activity.rows.items()},
        lineage.graph("vista:call/r1/lemma/kalman_filter/1", depth=2),
        {a: e.as_dict() for a, e in artifacts.index.items()},
    )
    assert before == after
    assert set(folded.values()) == {record.count()}


def test_how_far_behind_an_answer_is_can_be_asked(record, run):
    activity = Activity(record)
    activity.refresh()
    run.feed(json.dumps({"server": "lemma", "tool": "pca_project", "call": 3,
                         "status": "running"}))
    # Two events behind: the call, and the run->call edge beside it.
    assert activity.behind() == 2
    activity.refresh()
    assert activity.behind() == 0


# ------------------------------------------------------------------- activity


def test_a_declared_but_uncalled_tool_is_an_idle_row(record, run):
    """A9. Remove this and an untouched Vista teaches nothing."""
    activity = Activity(record)
    activity.refresh()

    waiting = activity.of("vista:tool/lemma/pca_project")
    assert waiting is not None, "a declared tool was an absence, not a row"
    assert waiting.status == IDLE
    assert waiting.calls == 0
    assert "vista:tool/lemma/pca_project" in [r.address for r in activity.idle()]


def test_a_status_is_always_the_sources_own_word(record, run):
    activity = Activity(record)
    activity.refresh()
    assert activity.of("vista:call/r1/lemma/kalman_filter/1").status == "finished"
    assert activity.of("vista:call/r1/qanat/read_section/2").status == "failed"
    assert activity.of("vista:tool/lemma/kalman_filter").status == "finished"


def test_an_error_sentence_is_the_emitters_own(record, run):
    activity = Activity(record)
    activity.refresh()
    row = activity.of("vista:call/r1/qanat/read_section/2")
    assert row.fields["error"].startswith("StoreBusy:")


def test_the_one_subtraction_is_labelled_with_whose_clock_it_was(record, run):
    activity = Activity(record)
    activity.refresh()
    row = activity.of("vista:call/r1/lemma/kalman_filter/1")
    assert row.elapsed == 6.0          # 09:31:02 -> 09:31:08, lemma's own clock
    assert row.elapsed_by == "lemma"


def test_a_single_clock_is_not_reported_rather_than_zero(record):
    """One timestamp is not a duration, and zero would read as instant."""
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                            "status": "running", "at": "09:31:02"}))
    activity = Activity(record)
    activity.refresh()
    row = activity.of("vista:call/r1/lemma/kalman_filter/1")
    assert row.elapsed is None
    assert "elapsed" not in row.as_dict()


def test_a_clock_vista_cannot_read_is_not_reported(record):
    ingest = Ingest(record, run="r1")
    for at in ("yesterday tea-time", "the third bell"):
        ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                                "status": "running", "at": at}))
    activity = Activity(record)
    activity.refresh()
    assert activity.of("vista:call/r1/lemma/kalman_filter/1").elapsed is None


def test_calls_are_counted_against_the_tool_and_its_server(record, run):
    activity = Activity(record)
    activity.refresh()
    assert activity.of("vista:tool/lemma/kalman_filter").calls == 2
    assert activity.of("vista:server/lemma").calls == 2
    assert activity.of("vista:server/qanat").calls == 1


def test_a_call_against_an_undeclared_tool_is_still_a_fact(record, run):
    """qanat never declared itself in this run; its call is not discarded."""
    activity = Activity(record)
    activity.refresh()
    assert activity.of("vista:tool/qanat/read_section").status == "failed"


def test_history_survives_the_run(record, run, tmp_path):
    """A4: the agent is long gone and the run is still readable."""
    record.close()
    reopened = Record(tmp_path / "record.sqlite3")
    activity = Activity(reopened)
    activity.refresh()
    assert activity.of("vista:call/r1/lemma/kalman_filter/1").status == "finished"
    assert activity.counts()["idle"] >= 1
    reopened.close()


# -------------------------------------------------------------------- lineage


def test_the_graph_joins_two_sources_at_one_node(record):
    """A1/A6: the run log and the lineage meet at one filing without reconciling."""
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "qanat", "tool": "read_section", "call": 1,
                            "status": "finished",
                            "ref": "qanat:filing/0000320193-24-000123"}))
    record.append(Event(
        "qanat",
        mint("metric", project="apple-run", metric="gross_margin"),
        "metric",
        {"project": "apple-run"},
        relations=(("keyed_by", "qanat:filing/0000320193-24-000123"),),
    ))

    lineage = Lineage(record)
    lineage.refresh()
    graph = lineage.graph("qanat:filing/0000320193-24-000123", depth=1)
    assert {e["edge"] for e in graph["edges"]} == {"read", "keyed_by"}
    assert len([n for n in graph["nodes"]
                if n["address"] == "qanat:filing/0000320193-24-000123"]) == 1


def test_a_walk_is_bounded_and_says_when_it_stopped(record):
    definition = mint("definition", project="apple-run", name="metrics")
    first = mint("table", project="apple-run", name="raw.prices")
    second = mint("table", project="apple-run", name="marts.returns")
    record.append(Event("qanat", definition, "definition",
                        relations=((PRODUCES, str(first)),)))
    record.append(Event("qanat", first, "table", relations=((FEEDS, str(second)),)))

    lineage = Lineage(record)
    lineage.refresh()
    near = lineage.graph(str(definition), depth=1)
    assert {n["address"] for n in near["nodes"]} == {str(definition), str(first)}
    assert near["truncated"] is True

    far = lineage.graph(str(definition), depth=2)
    assert str(second) in {n["address"] for n in far["nodes"]}
    assert far["truncated"] is False


def test_the_graph_is_walked_in_both_directions(record, run):
    lineage = Lineage(record)
    lineage.refresh()
    graph = lineage.graph("vela:chart/7", depth=1)
    assert graph["edges"] == [{
        "src": "vista:call/r1/lemma/kalman_filter/1",
        "edge": PRODUCED,
        "dst": "vela:chart/7",
    }]


def test_a_node_reached_across_an_edge_is_named_and_nothing_more(record, run):
    """A half-edge is a bug: the far node exists the moment the edge does."""
    lineage = Lineage(record)
    lineage.refresh()
    chart = lineage.node("vela:chart/7")
    assert chart is not None
    assert (chart.kind, chart.owner) == ("chart", "vela")
    assert chart.fields == {}, "Vista claimed something about a thing nobody described"


# ------------------------------------------------------------------ artifacts


def test_only_things_with_content_are_indexed(record, run):
    artifacts = Artifacts(record)
    artifacts.refresh()
    kinds = {a.kind for a in artifacts.all()}
    assert kinds == {"chart", "section"}
    assert artifacts.of("vista:server/lemma") is None, "a server is not a document"


def test_a_thing_mentioned_only_as_produced_is_still_openable(record, run):
    artifacts = Artifacts(record)
    artifacts.refresh()
    chart = artifacts.of("vela:chart/7")
    assert chart is not None
    assert chart.owner == "vela"
    assert chart.mentioned_by == ["vista:call/r1/lemma/kalman_filter/1"]


def test_the_index_holds_no_content(record, run):
    artifacts = Artifacts(record)
    artifacts.refresh()
    for entry in artifacts.all():
        assert not {"text", "body", "svg", "content"} & set(entry.as_dict())


# -------------------------------------------------------------------- gateway


def test_the_cache_is_not_a_copy(record, run, tmp_path):
    """A7: empty it mid-session and a reader sees exactly the same thing."""
    drawn = tmp_path / "chart-7.svg"
    drawn.write_text("<svg>first</svg>")
    record.append(Event("vela", mint("chart", chart=7), "chart", {"path": str(drawn)}))

    artifacts = Artifacts(record)
    artifacts.refresh()
    gateway = Gateway(artifacts)

    first = gateway.fetch("vela:chart/7")
    assert first.body == "<svg>first</svg>"
    assert first.cached is False
    assert gateway.fetch("vela:chart/7").cached is True

    assert gateway.empty() == 1
    again = gateway.fetch("vela:chart/7")
    assert again.body == first.body
    assert again.cached is False


def test_a_changed_source_changes_what_vista_shows(record, run, tmp_path):
    drawn = tmp_path / "chart-7.svg"
    drawn.write_text("<svg>first</svg>")
    record.append(Event("vela", mint("chart", chart=7), "chart", {"path": str(drawn)}))
    artifacts = Artifacts(record)
    artifacts.refresh()
    gateway = Gateway(artifacts)
    gateway.fetch("vela:chart/7")

    drawn.write_text("<svg>redrawn</svg>")
    assert gateway.fetch("vela:chart/7", refresh=True).body == "<svg>redrawn</svg>"


def test_an_unreachable_owner_says_so_and_never_returns_a_blank(record, run):
    """*Not reachable* and *empty* are different facts about a filing."""
    artifacts = Artifacts(record)
    artifacts.refresh()
    with pytest.raises(NotReachable) as raised:
        Gateway(artifacts).fetch("qanat:section/0000320193-24-000123/7")
    assert "project" in str(raised.value)


def test_a_thing_with_nothing_to_open_is_refused_by_name(record, run):
    artifacts = Artifacts(record)
    artifacts.refresh()
    with pytest.raises(NotReachable) as raised:
        Gateway(artifacts).fetch("vista:server/lemma")
    assert "nothing to open" in str(raised.value)


def test_a_chart_is_vela_s_and_vista_re_plots_nothing(record, tmp_path):
    """A14 restated for the gateway: the bytes are the ones Vela wrote."""
    drawn = tmp_path / "chart-9.svg"
    drawn.write_text("<svg><!-- drawn by vela --></svg>")
    record.append(Event("vela", mint("chart", chart=9), "chart", {"path": str(drawn)}))
    artifacts = Artifacts(record)
    artifacts.refresh()
    got = Gateway(artifacts).fetch("vela:chart/9")
    assert got.media == "svg"
    assert got.body == drawn.read_text()
    assert got.owner == "vela"
