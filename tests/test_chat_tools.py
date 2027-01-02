"""Declaring the reader's MCP servers: the words he types, and nothing invented.

The claims here are small and all of one kind -- **a declaration that cannot be
read stops the start-up instead of quietly shrinking the agent's hands.** A
reader who asked for three servers and got two would have an agent answering
differently from the one he described, with nothing on any screen saying which
two went missing.
"""
from __future__ import annotations

import json

import pytest

from vista.chat import tools


# ----------------------------------------------------------------- the flag


def test_a_flag_is_the_command_the_reader_would_type_himself():
    one = tools.from_flag(
        "lemma=/Users/x/.local/bin/uv --directory /Users/x/lemma run lemma")
    assert one.name == "lemma"
    assert one.command == "/Users/x/.local/bin/uv"
    assert one.args == ("--directory", "/Users/x/lemma", "run", "lemma")


def test_a_quoted_path_with_a_space_survives_the_split():
    one = tools.from_flag("vela=uv --directory '/Users/x/my charts' run vela")
    assert one.args == ("--directory", "/Users/x/my charts", "run", "vela")


@pytest.mark.parametrize("bad, why", [
    ("lemma", "NAME=COMMAND"),
    ("=uv run lemma", "needs a name"),
    ("lemma=", "nothing to run"),
    ("lemma=uv --directory 'unclosed", "does not quote evenly"),
])
def test_a_declaration_that_cannot_be_read_is_refused_by_name(bad, why):
    with pytest.raises(tools.DeclarationRefused) as refused:
        tools.from_flag(bad)
    assert why in str(refused.value)


# ----------------------------------------------------------------- the file


def test_a_file_holds_codexs_own_shape_whether_or_not_it_names_the_table(tmp_path):
    whole = tmp_path / "config.toml"
    whole.write_text(
        '[mcp_servers.vela]\ncommand = "uv"\nargs = ["run", "vela"]\n',
        encoding="utf-8")
    bare = tmp_path / "bare.toml"
    bare.write_text('[qanat]\ncommand = "uv"\n', encoding="utf-8")

    assert tools.from_file(whole) == [
        tools.Declared("vela", "uv", ("run", "vela"))]
    assert tools.from_file(bare) == [tools.Declared("qanat", "uv", ())]


def test_json_is_read_as_json(tmp_path):
    where = tmp_path / "servers.json"
    where.write_text(json.dumps(
        {"mcp_servers": {"lemma": {"command": "uv", "args": ["run", "lemma"]}}}),
        encoding="utf-8")
    assert tools.from_file(where)[0].args == ("run", "lemma")


def test_a_server_without_a_command_is_refused_rather_than_skipped(tmp_path):
    where = tmp_path / "servers.json"
    where.write_text(json.dumps({"mcp_servers": {"lemma": {"args": []}}}),
                     encoding="utf-8")
    with pytest.raises(tools.DeclarationRefused) as refused:
        tools.from_file(where)
    assert "needs 'command'" in str(refused.value)


def test_a_file_that_is_not_there_is_refused_with_the_path(tmp_path):
    with pytest.raises(tools.DeclarationRefused) as refused:
        tools.from_file(tmp_path / "nope.toml")
    assert "nope.toml" in str(refused.value)


# ---------------------------------------------------------- the declared set


def test_what_is_handed_to_the_provider_is_codexs_own_config_shape():
    declared = tools.read(flags=["vela=uv run vela", "lemma=uv run lemma"])
    assert declared.config() == {"mcp_servers": {
        "vela": {"command": "uv", "args": ["run", "vela"]},
        "lemma": {"command": "uv", "args": ["run", "lemma"]},
    }}


def test_declaring_nothing_sends_no_config_at_all():
    """A chat with no servers must hand the provider the handshake it had."""
    assert tools.read().config() == {}
    assert not tools.read()


def test_the_flag_wins_over_the_file_and_the_reader_can_see_why(tmp_path):
    where = tmp_path / "config.toml"
    where.write_text('[mcp_servers.vela]\ncommand = "old"\n', encoding="utf-8")
    declared = tools.read(flags=["vela=new --port 1"], files=[str(where)])
    assert declared.declared["vela"].command == "new"


def test_two_servers_with_one_name_are_refused():
    with pytest.raises(tools.DeclarationRefused) as refused:
        tools.Servers([tools.Declared("vela", "a"), tools.Declared("vela", "b")])
    assert "unique" in str(refused.value)


def test_the_declared_set_is_the_allowed_set():
    """The mechanical form of *these servers and nothing else*."""
    declared = tools.read(flags=["vela=uv run vela"])
    assert declared.allows("vela")
    assert not declared.allows("node_repl")
    assert not declared.allows("")
