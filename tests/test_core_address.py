"""The address book: every part comes from the owner, or the mint refuses.

The guard under test is the one that cannot be seen downstream once it is gone:
an address built from a field nobody sent. A placeholder makes two different
things share one name, and the graph then joins them silently -- which is the
one failure a reader has no way to notice.
"""
import pytest

from vista.core.address import (
    KINDS,
    OWNERS,
    Address,
    AddressRefused,
    is_address,
    mint,
    parse,
)


def test_every_kind_mints_from_its_own_words():
    """One address per kind, spelled owner:kind/parts, with nothing invented."""
    made = {
        "run": mint("run", run="run-7"),
        "server": mint("server", server="lemma"),
        "tool": mint("tool", server="lemma", tool="kalman_filter"),
        "call": mint("call", run="run-7", server="lemma", tool="kalman_filter", call=3),
        "company": mint("company", cik="0000320193"),
        "project": mint("project", project="apple-run"),
        "definition": mint("definition", project="apple-run", name="metrics"),
        "table": mint("table", project="apple-run", name="metrics"),
        "filing": mint("filing", accession="0000320193-24-000123"),
        "section": mint("section", accession="0000320193-24-000123", section=7),
        "metric": mint("metric", project="apple-run", metric="gross_margin"),
        "result": mint("result", call=3),
        "chart": mint("chart", chart=7),
    }
    assert set(made) == set(KINDS), "a kind exists that no test mints"
    assert str(made["call"]) == "vista:call/run-7/lemma/kalman_filter/3"
    assert str(made["filing"]) == "qanat:filing/0000320193-24-000123"
    assert str(made["company"]) == "qanat:company/0000320193"
    assert {a.owner for a in made.values()} <= set(OWNERS)


@pytest.mark.parametrize("absent", [None, "", "   "])
def test_a_field_nobody_sent_is_refused_by_name(absent):
    """Absence refuses, and the refusal says which field was missing.

    Delete the absence check in `mint` and this is the test that fails: the
    address becomes `qanat:filing/` or `qanat:filing/None`, both of which two
    different unknown filings would share.
    """
    with pytest.raises(AddressRefused) as raised:
        mint("filing", accession=absent)
    assert "accession" in str(raised.value)
    assert "nobody sent it" in str(raised.value)


def test_nothing_is_substituted_for_a_missing_part():
    """No placeholder reaches an address, however it is spelled."""
    for guess in ("unknown", "none", "null", "0", "-"):
        made = mint("filing", accession=guess)
        # The mint will happily carry a source that really said "unknown" --
        # what it may not do is supply it. Proven by the refusal above; here we
        # only assert the mint is not *rewriting* a real word.
        assert str(made) == f"qanat:filing/{guess}"


def test_a_part_may_not_smuggle_in_structure():
    """A slash would add a part and a colon a second owner; both are refused."""
    with pytest.raises(AddressRefused):
        mint("project", project="apple/run")
    with pytest.raises(AddressRefused):
        mint("project", project="qanat:project")


def test_an_unknown_kind_or_a_spare_field_is_refused():
    with pytest.raises(AddressRefused):
        mint("dataset", name="x")
    with pytest.raises(AddressRefused) as raised:
        mint("filing", accession="1", project="apple-run")
    assert "project" in str(raised.value)


def test_a_wrong_type_is_a_caller_bug_and_says_so():
    with pytest.raises(AddressRefused) as raised:
        mint("chart", chart={"id": 7})
    assert "dict" in str(raised.value)


def test_two_sources_naming_one_thing_mint_one_address():
    """The property the whole graph rests on.

    The run log mentions the filing a call read; the lineage mentions the
    filing a metric is keyed by. Neither knows about the other, and they must
    still land on one node.
    """
    from_the_run = mint("filing", accession="0000320193-24-000123")
    from_the_lineage = mint("filing", accession=" 0000320193-24-000123 ")
    assert from_the_run == from_the_lineage
    assert len({from_the_run, from_the_lineage}) == 1


def test_an_address_round_trips_through_its_string():
    for address in (
        mint("call", run="run-7", server="lemma", tool="kalman_filter", call=3),
        mint("section", accession="0000320193-24-000123", section=7),
        mint("chart", chart=7),
    ):
        assert parse(str(address)) == address


def test_parse_reads_shape_only_and_refuses_the_rest():
    assert is_address("vela:chart/7")
    assert not is_address("chart 7")
    assert not is_address("vela:chart")  # no part
    assert not is_address("vela:chart/7/extra")  # one part too many
    assert not is_address("qanat:chart/7")  # chart is Vela's
    assert not is_address(None)
    assert not is_address(7)


def test_prefix_is_what_a_stream_subscribes_to():
    call = mint("call", run="run-7", server="lemma", tool="kalman_filter", call=3)
    assert call.prefix == "vista:call"
    assert str(call).startswith("vista:call/run-7")


def test_an_address_compares_equal_to_its_own_string():
    """Projections key on strings; a mixed dict must not hold two of one thing."""
    chart = mint("chart", chart=7)
    assert isinstance(chart, Address)
    assert chart == "vela:chart/7"
    by_address: dict = {chart: 1}
    assert by_address["vela:chart/7"] == 1
