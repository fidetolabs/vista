"""The claim this file exists to prove: Vista computes nothing.

The comparison must call Lemma **in this file**, not through the adapter. An
earlier version compared the adapter's steps with the adapter's own whole-series
call: both went through the same method, so replacing the Lemma call with
invented arithmetic kept them agreeing and all 16 tests stayed green. A test
that passes with the thing it guards deleted was never evidence.
"""
from pathlib import Path

from lemma.kalman import kalman_filter

from vista.adapters import kalman
from vista.series import read_csv
from vista.session import Session

NILE = Path(__file__).resolve().parent.parent / "data" / "nile.csv"


def adapter():
    return kalman(
        read_csv(NILE, value="value", label="time"),
        process_variance=1469.1,
        measurement_variance=15099.0,
    )


def test_every_drawn_number_equals_lemmas_own_whole_series_answer():
    source = adapter()
    series = read_csv(NILE, value="value", label="time")
    whole = kalman_filter(list(series.values), **source.parameters)
    steps = list(Session(source).run())

    assert len(steps) == 100
    for n, step in enumerate(steps):
        assert step.state["filtered_mean"] == whole["filtered_means"][n]
        assert step.state["variance"] == whole["filtered_variances"][n]
        assert step.state["gain"] == whole["kalman_gains"][n]
        assert step.state["predicted_mean"] == whole["predicted_means"][n]


def test_the_observation_drawn_is_the_one_that_was_recorded():
    series = read_csv(NILE, value="value", label="time")
    steps = list(Session(adapter()).run())
    assert [s.values["observation"] for s in steps] == series.values
    assert [s.t for s in steps] == series.labels


def test_the_band_is_the_filtered_mean_and_lemmas_own_variance():
    import math

    steps = list(Session(adapter()).run())
    for step in steps:
        spread = 2.0 * math.sqrt(step.state["variance"])
        assert math.isclose(step.state["band_high"] - step.state["filtered_mean"], spread)
        assert math.isclose(step.state["filtered_mean"] - step.state["band_low"], spread)


def test_a_session_records_every_step_it_handed_out():
    session = Session(adapter())
    handed = list(session.run())
    assert len(session.steps) == len(handed) == 100
    assert session.steps[0].step == 0 and session.steps[-1].step == 99


def test_the_filter_is_watched_through_the_declared_view():
    assert adapter().view == "line_band"
    assert all(step.view == "line_band" for step in Session(adapter()).run())
