"""The renderer's proof, run where the renderer actually runs.

**A JavaScript renderer checked by a Python test is a Python test**, and what
needed checking here is the DOM: that a child arriving before its parent still
lands in the right place, that a bound value reaches the screen and an unbound
one shows its path, and that a component nobody advertised is refused out loud.
So the check is `tests/a2ui_check.mjs`, written against a minimal fake
`document`, and this file is the wire that makes `pytest` run it -- one command
runs the whole suite, which is the only way a check gets run at all.

The catalog is handed over as a file rather than looked up by the script,
because the renderer and the server disagreeing about what exists is the
failure the catalog was built to prevent and a second copy of the list is how
that disagreement starts.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from vista.core import catalog

REPO = Path(__file__).resolve().parent.parent
CHECK = REPO / "tests" / "a2ui_check.mjs"


def test_the_renderer_turns_a_stream_of_messages_into_the_right_dom(tmp_path):
    node = shutil.which("node")
    if node is None:
        # Skipped rather than failed: the renderer ships as an asset the
        # browser runs, so a machine with no Node can still install, serve and
        # test Vista. The check is not optional where it matters -- CI and the
        # author's machine both have Node -- but a missing runtime is a missing
        # runtime and not a broken renderer.
        pytest.skip("node is not installed; the renderer check needs it")

    asset = tmp_path / "catalog.json"
    asset.write_text(catalog.as_json(), encoding="utf-8")

    done = subprocess.run(
        [str(node), str(CHECK), str(asset)],
        cwd=REPO, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, (
        "the A2UI renderer check failed:\n"
        f"{done.stdout}\n{done.stderr}"
    )
    # The script says how much it checked, and a run that checks nothing passes
    # for the wrong reason.
    assert "checks passed" in done.stdout, done.stdout + done.stderr

STATIC = REPO / "src" / "vista" / "static" / "core"
COMPOSED = ("parts.js", "a2ui.js", "widgets.js")


def _code_of(name: str) -> str:
    """One asset with its comments stripped.

    Comments may name a tool -- that is a file explaining its own rule to the
    next reader, and the wrapper has been held to the same distinction since
    the rule was written. The CODE may not.
    """
    import re

    said = (STATIC / name).read_text(encoding="utf-8")
    said = re.sub(r"/\*.*?\*/", "", said, flags=re.S)
    return re.sub(r"^\s*//.*$", "", said, flags=re.M)


@pytest.mark.parametrize("name", COMPOSED)
def test_the_composed_screen_knows_no_tool(name):
    """The rule the pages live under reaches the widgets unchanged.

    A widget named after a tool, or one that knows a tool's URL, is a widget
    that must be edited the day a fourth source arrives -- and the catalog the
    agent composes from would then depend on which servers happen to be
    running. `PAGE_OWNER` in `core.js` stays the one stated exception.
    """
    code = _code_of(name).lower()
    for tool in ("qanat", "lemma", "vela"):
        assert tool not in code, f"{name} names {tool}"


@pytest.mark.parametrize("name", COMPOSED)
def test_a_widget_may_not_read_for_itself(name):
    """The whole safety claim of the chat, checked on the shipped file.

    Every value on a composed screen was bound by Vista, server-side, after the
    agent finished composing. A widget that could fetch would be a second,
    unaudited path to the screen -- so there is no read in these files at all,
    and the one `fetch` that exists is the renderer asking for the catalog,
    which is an asset describing the page to itself rather than a read.
    """
    code = _code_of(name)
    assert "/api/" not in code, f"{name} calls a read of its own"
    assert "EventSource" not in code, f"{name} opens a stream of its own"
    if name != "a2ui.js":
        assert "fetch" not in code, f"{name} fetches"
