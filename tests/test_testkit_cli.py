"""Argument parsing and the --real warning of ``python -m bridge.testkit look`` (ON-025)."""

from __future__ import annotations

import json

import pytest

from bridge.testkit import __main__ as cli
from bridge.testkit import SandboxError

WARNING = "look --real starts a real harness; a harness turn needs the operator's yes (AGENTS.md)."


def test_parse_defaults():
    args = cli.build_parser().parse_args(["look"])
    assert args.command == "look"
    assert args.real is False
    assert args.folder == []
    assert args.send is None
    assert args.out is None
    assert args.on_screen is False


def test_parse_all_options():
    args = cli.build_parser().parse_args(
        ["look", "--real", "--folder", "a", "--folder", "b", "--send", "hi", "--out", "o", "--on-screen"]
    )
    assert args.real and args.on_screen
    assert args.folder == ["a", "b"]
    assert (args.send, args.out) == ("hi", "o")


def test_real_prints_warning_before_launch(monkeypatch, capsys):
    seen = {}

    async def fake_look(args, out):
        seen["stderr_at_launch"] = capsys.readouterr().err
        return {"screen": "s", "text": "t", "errors": "e", "turn": None}

    monkeypatch.setattr(cli, "_look", fake_look)
    assert cli.main(["look", "--real"]) == 0
    assert WARNING in seen["stderr_at_launch"]
    assert json.loads(capsys.readouterr().out)["turn"] is None


def test_fake_has_no_warning(monkeypatch, capsys):
    async def fake_look(args, out):
        return {"screen": "s", "text": "t", "errors": "e", "turn": None}

    monkeypatch.setattr(cli, "_look", fake_look)
    assert cli.main(["look"]) == 0
    assert capsys.readouterr().err == ""


def test_sandbox_error_exits_1(monkeypatch, capsys):
    async def boom(args, out):
        raise SandboxError("nope")

    monkeypatch.setattr(cli, "_look", boom)
    assert cli.main(["look"]) == 1
    assert "nope" in capsys.readouterr().err
