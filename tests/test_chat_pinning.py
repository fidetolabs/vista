"""Pinning: the one path neither worker owned, and so neither one built.

The chat shell was one subagent's file and the dashboard store was another's,
and the acceptance that joins them -- *a widget in a chat can be pinned to a
named dashboard* -- fell in the gap between them. It is asserted here so it
cannot fall in again.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

SHELL = (Path(__file__).resolve().parent.parent
         / "src" / "vista" / "static" / "chat" / "chat.js").read_text(encoding="utf-8")


def test_the_shell_has_a_pin_control_and_a_way_to_send_it():
    assert "pinControl" in SHELL, "a turn with widgets and no way to keep them"
    assert "/chat/dashboards" in SHELL


def test_a_pin_carries_the_composition_and_never_the_data():
    """**A pin copies the question, not the answer.**

    A value that reached a dashboard file could later be served under today's
    date, which is the one lie this product exists to prevent. The board
    refuses it at the door too -- this asserts the shell never offers it.
    """
    lifted = SHELL[SHELL.index("export function compositionOf"):]
    lifted = lifted[:lifted.index("export function pinControl")]
    assert "updateComponents" in lifted
    for forbidden in ("updateDataModel", "contents", "dataModel"):
        assert forbidden not in lifted, (
            f"the shell lifts {forbidden} into a pin; a board binds fresh and "
            f"must hold no values"
        )


def test_the_shell_does_not_work_out_a_board_id_from_a_name():
    """A page may not decide what something is called in a store.

    The first version slugged the name itself, and pinning to an existing
    board answered *no dashboard 'the morning run'* -- found by clicking it.
    """
    pinning = SHELL[SHELL.index("async function pin("):]
    pinning = pinning[:pinning.index("async function ask(")]
    assert "board.id" in pinning
    assert "toLowerCase" not in pinning and "replace(" not in pinning


def test_pinning_asks_which_dashboard():
    """One job per dashboard, so the moment to say which job is the moment you
    decide to keep watching something."""
    assert "which dashboard?" in SHELL


def test_enter_sends_and_shift_enter_breaks_the_line():
    """**A chat where sending costs a mouse reach is a form, not a chat.**

    It is a textarea so a long question can have paragraphs, and a textarea's
    own Enter is a newline -- so the key is taken over, with shift left alone.
    """
    shell = SHELL
    keydown = shell[shell.index("parts.question.addEventListener('keydown'"):]
    keydown = keydown[:keydown.index("});")]
    assert "event.shiftKey" in keydown, "shift-enter would no longer break a line"
    assert "preventDefault" in keydown
    assert "send()" in keydown


def test_a_syllable_being_composed_is_not_sent():
    """**While Korean is being composed, Enter COMMITS the syllable.**

    Sending on that Enter cuts a word in half and posts it. The author writes
    Korean, so this guard is not a nicety.
    """
    keydown = SHELL[SHELL.index("parts.question.addEventListener('keydown'"):]
    keydown = keydown[:keydown.index("});")]
    assert "isComposing" in keydown and "229" in keydown
