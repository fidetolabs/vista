import pytest

from vista.step import Step, StepRejected, StepRing, StepRingFull


def a_step(**over):
    return Step(**{"stage": "s", "step": 0, "t": "1871", **over})


def test_a_step_needs_a_known_view():
    with pytest.raises(StepRejected, match="unknown view"):
        a_step(view="sparkline")


def test_a_step_needs_a_stage():
    with pytest.raises(StepRejected, match="stage"):
        a_step(stage="")


def test_a_non_numeric_value_is_refused_at_the_boundary():
    with pytest.raises(StepRejected, match="must be a number"):
        a_step(values={"observation": "1120"})


def test_the_ring_refuses_past_its_cap_instead_of_dropping_the_oldest():
    ring = StepRing(capacity=2)
    ring.append(a_step(step=0))
    ring.append(a_step(step=1))
    with pytest.raises(StepRingFull, match="cap of 2"):
        ring.append(a_step(step=2))
    assert [s.step for s in ring] == [0, 1], "the beginning must survive the refusal"


def test_step_numbers_must_increase():
    ring = StepRing()
    ring.append(a_step(step=5))
    with pytest.raises(StepRejected, match="must increase"):
        ring.append(a_step(step=5))


def test_a_ref_is_carried_untouched():
    step = a_step(ref="doc:0001#section=item7&chars=120-460")
    assert step.as_message()["ref"] == "doc:0001#section=item7&chars=120-460"


def test_from_message_rejects_an_unknown_field():
    with pytest.raises(StepRejected, match="unknown field"):
        Step.from_message({"stage": "s", "step": 0, "colour": "red"})


def test_from_message_names_a_missing_field():
    with pytest.raises(StepRejected, match="'stage'"):
        Step.from_message({"step": 0})
