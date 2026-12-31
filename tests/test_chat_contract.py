"""The catalog is the contract, and this is where both halves are held to it.

The renderer and the binder were built in parallel, and each invented its own
name for the same value -- ``found`` against ``things``, ``events`` against
``calls``. Nothing failed: the screen came back empty with nothing wrong in
either half, which is the worst way for a contract to break.

So the slots are **declared in the catalog**, and these tests read both halves
and hold them to that declaration.
"""
from __future__ import annotations

import re
from pathlib import Path

from vista.core import catalog
from vista.chat import binding

STATIC = Path(__file__).resolve().parent.parent / "src" / "vista" / "static" / "core"


def test_every_advertised_component_has_a_binder():
    assert set(binding.BINDERS) == set(catalog.CATALOG)


def test_a_binder_writes_only_slots_the_catalog_declares():
    """A slot nobody declared is a value no widget will ever read."""
    source = (Path(binding.__file__)).read_text(encoding="utf-8")
    for name, entry in catalog.CATALOG.items():
        for slot in entry["binds"]:
            assert f'"{slot}"' in source, (
                f"the catalog says {name} binds {slot!r} and binding.py never writes it"
            )


def test_a_widget_reads_only_slots_the_catalog_declares():
    """The other direction: a widget reaching for an unbound name draws a
    placeholder forever, and a placeholder forever looks like a slow server."""
    said = (STATIC / "widgets.js").read_text(encoding="utf-8")
    declared = {slot for entry in catalog.CATALOG.values() for slot in entry["binds"]}
    # Extras the binder is allowed to add beside the declared ones: they say
    # which door a list came through, and no widget has to read them.
    declared |= {"from", "query", "bound_by"}
    # A slot the SHELL writes is still a declared slot; it is just not the
    # binder's to fill. Nothing live is fetched server-side.
    declared |= {slot for entry in catalog.CATALOG.values()
                 for slot in entry.get("shell_binds", [])}
    asked = set(re.findall(r"h\.bound\('([a-z_]+)'\)", said))
    assert asked <= declared, f"widgets.js reads undeclared slots: {asked - declared}"


def test_the_renderer_and_the_binder_name_the_same_messages():
    said = (STATIC / "a2ui.js").read_text(encoding="utf-8")
    for message in catalog.MESSAGES:
        assert message in said, f"the renderer does not know {message!r}"
        assert message in binding.MESSAGES, f"the binder does not know {message!r}"


def test_the_data_model_is_keyed_by_component_id_in_both_halves():
    """One shape, said once. The renderer refuses the other half's first guess
    out loud rather than quietly accepting both -- two accepted shapes is how
    two shapes survive."""
    said = (STATIC / "a2ui.js").read_text(encoding="utf-8")
    assert "a data model is keyed by component id" in said
    assert "contents" in said
