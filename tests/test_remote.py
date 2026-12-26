"""Remote serving is opt-in, the guard is strict, and the program explains itself."""
import pytest

from vista import reachable
from vista.cli import allowed_hosts, build_parser, main


def parse(*extra):
    return build_parser().parse_args(["serve", "--data", "data/nile.csv", *extra])


def test_the_default_bind_is_loopback():
    assert parse().host == "127.0.0.1"
    assert reachable.is_loopback(parse().host)


def test_zero_host_is_refused_with_its_reason(capsys):
    assert main(["serve", "--data", "data/nile.csv", "--host", "0.0.0.0"]) == 2
    assert "every network this machine joins" in capsys.readouterr().err


def test_the_guard_accepts_only_what_it_was_told_to_serve():
    hosts = allowed_hosts(parse("--host", "100.79.158.104", "--port", "8770"))
    assert "100.79.158.104:8770" in hosts
    assert "*" not in hosts
    assert "evil.example" not in hosts


def test_an_extra_host_is_opt_in():
    assert "my.name" in allowed_hosts(parse("--allow-host", "my.name"))


def test_a_tailnet_address_is_not_loopback():
    assert not reachable.is_loopback("100.79.158.104")


def test_the_hint_names_the_real_interpreter_not_the_venv_symlink():
    text = reachable.hint("100.79.158.104", 8770, "RemoteDisconnected")
    assert reachable.interpreter() in text
    # The prose may mention the symlink -- it is part of the explanation. The
    # commands the reader pastes must not: the firewall matches the binary.
    commands = [line for line in text.splitlines() if "socketfilterfw" in line]
    assert len(commands) == 2
    assert all(reachable.interpreter() in line for line in commands)
    assert not any(".venv/bin/python" in line for line in commands)


def test_the_hint_offers_the_route_that_needs_no_password():
    text = reachable.hint("100.79.158.104", 8770, "RemoteDisconnected")
    assert "tailscale serve --bg 8770" in text
    assert "--allow-host" in text


def test_the_probe_reports_a_dead_port_rather_than_raising():
    assert reachable.probe("127.0.0.1", 9, timeout=0.5) is not None
