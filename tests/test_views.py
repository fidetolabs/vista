"""The two new views, asserted on real recorded data.

Both renderers sit behind the one step contract. The contract gained `marks`
for this: a boundary set is not a number, and a count of five cannot show the
fourth boundary moving, which is the thing a change detector teaches.
"""
import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from vista.adapters import fit, projection, segments
from vista.series import read_csv, read_table
from vista.session import Session
from vista.step import Step, StepRejected
from vista.web import build_app

DATA = Path(__file__).resolve().parent.parent / "data"


def nile():
    return read_csv(DATA / "nile.csv", value="value", label="time")


def iris():
    return read_table(DATA / "iris.csv", label="species")


# ----------------------------------------------------------- the contract bit

def test_a_step_can_carry_the_positions_its_method_decided():
    step = Step(stage="s", step=1, t="1", marks=(3.0, 9.0))
    assert step.as_message()["marks"] == [3.0, 9.0]
    assert Step.from_message(step.as_message()).marks == (3.0, 9.0)
    with pytest.raises(StepRejected):
        Step(stage="s", step=1, t="1", marks=("here",))


# -------------------------------------------------------------- the segments

def test_every_boundary_on_the_wire_is_the_one_lemma_decided():
    source = segments(nile(), penalty=50000.0, min_segment_length=5)
    last = list(source.steps())[-1]
    whole = source.whole_series()
    assert list(last.marks) == [float(b) for b in whole["breakpoints"]]
    assert last.state["segment_mean"] == whole["segments"][-1]["mean"]
    assert last.state["within_segment_sse"] == whole["within_segment_sse"]


def test_a_later_observation_really_does_move_a_boundary():
    """The claim the view exists to show, checked on the Nile itself."""
    runs = list(segments(nile(), penalty=20000.0, min_segment_length=5).steps())
    revised = [s.step for s in runs if s.state["revised"]]
    assert revised, "no boundary was ever re-decided; the view has nothing to show"

    moved = runs[revised[0]]
    before = runs[revised[0] - 1]
    gone = set(before.marks) - set(moved.marks)
    assert gone, "a 'revision' that only added a boundary is not a revision"


def test_the_boundary_set_grows_with_what_the_partition_knows():
    runs = list(segments(nile(), penalty=50000.0, min_segment_length=5).steps())
    assert runs[0].marks == () and runs[0].state["boundaries"] == 0
    assert len(runs[-1].marks) == runs[-1].state["boundaries"] > 0
    assert all(0 <= m < len(runs) for m in runs[-1].marks)


def test_the_penalty_is_a_dial_and_moving_it_rebuilds():
    cheap = segments(nile(), penalty=5000.0, min_segment_length=5)
    dear = cheap.rebuild({"penalty": 200000.0, "min_segment_length": 5})
    assert len(list(cheap.steps())[-1].marks) > len(list(dear.steps())[-1].marks)


# ------------------------------------------------------------------ the cloud

def test_the_cloud_is_not_a_one_method_view():
    table = iris()
    assert projection(table).view == fit(table).view == "cloud"
    assert projection(table).stage != fit(table).stage


def test_every_coordinate_and_axis_came_from_pca_project():
    from lemma.decomposition import pca_project

    source = projection(iris(), components=3)
    last = list(source.steps())[-1]
    whole = pca_project(source.rows, n_components=3, standardize=False)
    assert [last.values["c1"], last.values["c2"], last.values["c3"]] == whole["scores"][-1]
    assert last.state["explained_1"] == whole["explained_variance_ratio"][0]
    assert last.state["axis1_f1"] == whole["components"][0][0]
    assert last.state["explained_3"] == whole["explained_variance_ratio"][2]


def test_every_fitted_line_came_from_theil_sen_fit():
    from lemma.regression import theil_sen_fit

    table = iris()
    source = fit(table, x="petal_length", y="petal_width")
    last = list(source.steps())[-1]
    whole = theil_sen_fit(table.columns["petal_length"], table.columns["petal_width"])
    assert last.state["slope"] == whole["slope"]
    assert last.state["intercept"] == whole["intercept"]
    assert last.values["c1"] == table.columns["petal_length"][-1]


def test_a_fit_the_method_refuses_leaves_the_point_and_no_line():
    """Two identical x values: Lemma refuses, so the page gets no line."""
    source = fit(iris(), x="petal_length", y="petal_width")
    runs = list(source.steps())
    assert runs[0].state == {} and runs[0].values["c1"] is not None
    assert "slope" in runs[-1].state


# --------------------------------------------------------------- on the wire

def stream(source):
    app = build_app(lambda: Session(source, capacity=400), tick=0.0)
    text = TestClient(app).get("/events").text
    out = []
    for block in text.strip().split("\n\n"):
        name = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        out.append((name, data))
    return out


def test_the_browser_is_told_the_view_and_receives_the_marks():
    got = stream(segments(nile(), penalty=50000.0, min_segment_length=5))
    assert got[0][1]["view"] == "segments"
    last = [d for name, d in got if name == "step"][-1]
    assert last["marks"] and all(isinstance(m, float) for m in last["marks"])


def test_the_cloud_reaches_the_browser_with_three_coordinates():
    got = stream(projection(iris(), components=3))
    assert got[0][1]["view"] == "cloud"
    last = [d for name, d in got if name == "step"][-1]
    assert all(isinstance(last["values"][k], float) for k in ("c1", "c2", "c3"))
    assert last["state"]["explained_1"] > last["state"]["explained_2"]
