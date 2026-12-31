"""The catalog is a contract, and these tests are what makes it one.

A catalog nobody checks is a list of hopes: an entry that binds through a read
Vista does not have, or takes an address kind nobody mints, fails only when a
reader asks the question it was written for. These run first.
"""
from __future__ import annotations

import json

import pytest

from vista.core import catalog
from vista.core.address import KINDS


def test_every_entry_binds_through_a_read_vista_actually_has():
    """A widget needing a seventh read is a widget whose question is wrong."""
    for name, entry in catalog.CATALOG.items():
        for read in entry["reads"]:
            assert read in catalog.READS, (
                f"{name} binds through {read!r}, which is not one of the six reads"
            )


def test_every_address_property_names_kinds_the_address_book_mints():
    """An entry says what KIND of address it takes, never what data it holds."""
    for name, entry in catalog.CATALOG.items():
        for prop, spec in entry["properties"].items():
            assert spec["type"] in catalog.TYPES, f"{name}.{prop}: {spec['type']}"
            for kind in spec.get("of_kind", []):
                assert kind in KINDS, (
                    f"{name}.{prop} accepts kind {kind!r}, which Vista cannot mint"
                )


def test_a_widget_that_takes_an_address_binds_through_something():
    """Taking an address and reading nothing means the values came from
    somewhere else -- which is the one thing no widget may do."""
    for name, entry in catalog.CATALOG.items():
        takes_address = any(spec["type"] in ("address", "addresses")
                            for spec in entry["properties"].values())
        if takes_address:
            assert entry["reads"], (
                f"{name} takes an address and binds through no read: where "
                f"would its values come from?"
            )


def test_a_component_vista_does_not_advertise_is_refused_with_the_list():
    with pytest.raises(catalog.CatalogRefused) as refused:
        catalog.check("PieOfEverything", {})
    said = str(refused.value)
    assert "PieOfEverything" in said
    # The refusal is handed to the agent verbatim, so it must say what DOES
    # exist -- a model told only "no" guesses again.
    assert "Thing" in said


def test_a_missing_property_is_refused_by_name_and_with_its_meaning():
    with pytest.raises(catalog.CatalogRefused) as refused:
        catalog.check("Thing", {})
    assert "address" in str(refused.value)
    assert "the thing to show" in str(refused.value)


def test_an_invented_property_is_refused_rather_than_ignored():
    with pytest.raises(catalog.CatalogRefused) as refused:
        catalog.check("Thing", {"address": "qanat:table/check/metrics.pe",
                                "colour": "red"})
    assert "colour" in str(refused.value)


def test_a_composition_the_catalog_allows_passes():
    catalog.check("Thing", {"address": "qanat:table/check/metrics.pe"})
    catalog.check("Lineage", {"address": "qanat:table/check/metrics.pe",
                              "depth": 2})
    catalog.check("Note", {"text": "the rank flipped twice this year"})


def test_the_asset_carries_what_the_renderer_and_the_model_both_need():
    got = json.loads(catalog.as_json())
    assert set(got) == {"catalog", "reads", "messages", "kinds"}
    assert set(got["catalog"]) == set(catalog.CATALOG)
    for entry in got["catalog"].values():
        # Every entry tells the model what question it answers. An entry with
        # no `says` is an entry a model will either never pick or pick wrongly.
        assert entry["says"].strip()


def test_the_catalog_names_no_tool():
    """The widgets are the record's shapes, not any one tool's.

    `PAGE_OWNER` in the wrapper is the single stated exception to this rule,
    and it is in the wrapper -- a catalog entry named after a tool would make
    the agent's vocabulary depend on which servers happen to be running.
    """
    said = catalog.as_json().lower()
    for tool in ("qanat", "lemma", "vela"):
        assert tool not in said, f"the catalog names {tool}"
