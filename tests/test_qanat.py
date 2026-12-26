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


def test_a_per_filing_value_refuses_to_guess_a_section(source):
    """It used to open sections[0], which made every point look like Item 1."""
    step = list(Session(source).run())[0]
    with pytest.raises(ValueError, match="points at no one of them"):
        source.resolve(step.ref)


def test_layer_two_lists_the_sections_with_their_cost_and_no_bodies(source):
    step = list(Session(source).run())[0]
    inside = source.describe(step.ref)
    assert inside["sections"], "a held filing has sections"
    first = inside["sections"][0]
    assert set(first) == {"section", "chars", "pages", "rule"}
    assert first["chars"] > 0 and first["pages"] >= 1
    assert "text" not in first, "lengths and never bodies"


def test_a_point_opens_the_stored_text_with_its_range(source):
    step = list(Session(source).run())[0]
    name = source.describe(step.ref)["sections"][-1]["section"]
    got = source.resolve(step.ref, name)
    assert got["section"] == name
    assert got["document"] == step.ref.removeprefix("qanat:")
    assert got["text"].strip(), "the panel must have text in it"
    start, end = got["document_chars"]
    assert end - start == len(got["text"])
    assert got["rule"] and got["section"]


def test_a_ref_from_another_tool_is_refused(source):
    with pytest.raises(ValueError, match="not a Qanat reference"):
        source.resolve("jsonl:7")
    with pytest.raises(ValueError, match="not a Qanat reference"):
        source.describe("jsonl:7")


def test_the_text_is_qanats_own_answer_not_vistas(source):
    """Deleting the read_section call must empty the panel, not change it."""
    from qanat.reading import read_section

    step = list(Session(source).run())[0]
    name = source.describe(step.ref)["sections"][0]["section"]
    got = source.resolve(step.ref, name)
    direct = read_section(source.store, source.project, got["document"], name)
    assert got["text"] == direct["text"]


def test_the_watcher_reopens_the_store_each_round():
    """A connection opened on an empty project went on reporting it empty.

    Structural, and deliberately so: the end-to-end proof is a real ingest,
    which no test should run. This only stops the fix being quietly undone.
    """
    from vista.adapters.qanat import progress

    watcher = progress(str(PROJECT))
    first = watcher.store
    watcher._snapshot()
    assert watcher.store is not first, "the same connection cannot see new writes"
