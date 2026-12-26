"""The Qanat adapter, against the author's own project.

Skipped where that project is absent, so the suite stays honest on a clean
machine rather than quietly asserting nothing.
"""
from pathlib import Path

import pytest

from vista.session import Session

PROJECT = Path("/Users/swsong/fidetolabs/qanat-check")
pytestmark = pytest.mark.skipif(
    not (PROJECT / "qanat.yaml").exists(), reason="no local Qanat project to read"
)


@pytest.fixture(scope="module")
def source():
    from vista.adapters.qanat import metric

    return metric(str(PROJECT), metric="filing_tone")


def test_every_value_is_a_row_qanat_wrote(source):
    steps = list(Session(source).run())
    frame = source.store.rows("metrics.filing_tone", order_by="date, subject")
    assert len(steps) == len(frame)
    assert [s.values["observation"] for s in steps] == [float(v) for v in frame["value"]]


def test_each_step_names_the_filing_it_came_from(source):
    steps = list(Session(source).run())
    assert all(s.ref and s.ref.startswith("qanat:") for s in steps)
    assert len({s.ref for s in steps}) == len(steps), "one filing per value here"


def test_a_point_opens_the_stored_text_with_its_range(source):
    step = list(Session(source).run())[0]
    got = source.resolve(step.ref)
    assert got["document"] == step.ref.removeprefix("qanat:")
    assert got["text"].strip(), "the panel must have text in it"
    start, end = got["document_chars"]
    assert end - start == len(got["text"])
    assert got["rule"] and got["section"]


def test_a_ref_from_another_tool_is_refused(source):
    with pytest.raises(ValueError, match="not a Qanat reference"):
        source.resolve("jsonl:7")


def test_the_text_is_qanats_own_answer_not_vistas(source):
    """Deleting the read_section call must empty the panel, not change it."""
    from qanat.reading import read_section

    step = list(Session(source).run())[0]
    got = source.resolve(step.ref)
    direct = read_section(source.store, source.project, got["document"], got["section"])
    assert got["text"] == direct["text"]
