"""Which algorithm made this metric, read out of the transform that made it.

The author's ruling of 2026-12-30: processing stays declared in Qanat and a
transform **imports lemma as a library**, so the shipped math is Lemma's and
the lineage is Qanat's. That makes *this metric was made with this algorithm* a
fact written down in the transform's own script -- and these tests hold Vista
to reading it rather than inventing it.
"""
from __future__ import annotations

import pytest

from vista.core.projections.lineage import Lineage
from vista.core.record import Record
from vista.core.sources import qanat as source


@pytest.fixture()
def record(tmp_path):
    made = Record(tmp_path / "record.sqlite3")
    yield made
    made.close()


def write(tmp_path, name: str, text: str) -> str:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_a_python_transform_that_imports_an_algorithm_says_so(tmp_path):
    script = write(tmp_path, "pe_smoothed.py", """
import pandas as pd
from lemma.kalman import kalman_filter

def run(frame):
    return kalman_filter(frame["value"].tolist(), 0.01, 0.5, 20.0, 1.0)
""")
    assert source.algorithms_in(script) == ["kalman_filter"]


def test_a_dotted_call_counts_and_a_mention_in_prose_does_not(tmp_path):
    """A script that TALKS about an algorithm has not used one.

    The distinction is the whole value of reading the script: a comment saying
    "a Kalman filter would smooth this" is a plan, and recording it as a use
    would put a relation in the record that the code does not support.
    """
    used = write(tmp_path, "a.py", "import lemma\nout = lemma.regression.theil_sen_fit(x, y)\n")
    assert source.algorithms_in(used) == ["theil_sen_fit"]

    talked = write(tmp_path, "b.sql", "-- a lemma kalman filter would smooth this one day\nSELECT 1\n")
    assert source.algorithms_in(talked) == []


def test_a_script_nobody_can_read_states_nothing(tmp_path):
    """Silence, not an empty fact. No file means no edge, not 'uses nothing'."""
    assert source.algorithms_in(str(tmp_path / "gone.py")) == []


def test_the_edge_runs_both_ways_from_one_statement(record):
    """A metric can be asked what made it; an algorithm what it was used for."""
    graph = {
        "project": "check",
        "root": "/nowhere",
        "jobs": [{
            "id": "pe_smoothed",
            "kind": "transform",
            "script": "transforms/pe_smoothed.py",
            "algorithms": ["kalman_filter"],
            "from": ["metrics.pe"],
            "to": ["metrics.pe_smoothed"],
        }],
        "tables": [{"ref": "metrics.pe_smoothed", "stage": "metrics"}],
        "edges": [],
    }
    source.record_project(record, "check", read=lambda _: graph)

    definition = "qanat:definition/check/pe_smoothed"
    algorithm = "vista:tool/lemma/kalman_filter"
    assert (source.USED, algorithm) in record.relations_of(definition)
    assert (source.USED, definition) in [
        (edge, src) for edge, src in record.relations_to(algorithm)
    ]

    lineage = Lineage(record)
    lineage.refresh()
    around = lineage.graph(algorithm, depth=2)
    reached = {n["address"] for n in around["nodes"]}
    assert "qanat:table/check/metrics.pe_smoothed" in reached, (
        "an algorithm must reach the metric it helped make"
    )


def test_a_transform_using_nothing_states_no_edge(record):
    graph = {
        "project": "check", "root": "/nowhere",
        "jobs": [{"id": "pe", "kind": "transform", "script": "transforms/pe.sql",
                  "algorithms": [], "from": ["metrics.eps_annual"], "to": ["metrics.pe"]}],
        "tables": [{"ref": "metrics.pe", "stage": "metrics"}],
        "edges": [],
    }
    source.record_project(record, "check", read=lambda _: graph)
    edges = {edge for edge, _ in record.relations_of("qanat:definition/check/pe")}
    assert source.USED not in edges
