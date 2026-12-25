"""Argument parsing and the --real warning of ``python -m bridge.testkit look`` (ON-025)."""

from __future__ import annotations

import json
import tempfile

import pytest

from bridge.testkit import __main__ as cli
from bridge.testkit import SandboxError

WARNING = "look --real starts a real harness; a harness turn needs the operator's yes (AGENTS.md)."


@pytest.fixture(autouse=True)
def _own_temp_folder(monkeypatch, tmp_path):
    """`look` without --out makes a folder in the temp folder, also when a test only plays it."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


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


class _App:
    def __init__(self, chosen, waits_ok=True):
        self.chosen, self.waits_ok, self.js = chosen, waits_ok, []

    async def eval(self, js, **_):
        self.js.append(js)
        return {"index": 0} if len(self.js) == 1 else self.chosen

    async def wait_until(self, js, **_):
        if not self.waits_ok:
            raise SandboxError("timed out")
        return True


def test_choose_harness_ok():
    import asyncio

    app = _App(True)
    asyncio.run(cli._choose_harness(app, "claude"))
    assert "claude" in app.js[1]


def test_choose_harness_missing_select_fails():
    import asyncio

    with pytest.raises(SandboxError, match="no harness choice"):
        asyncio.run(cli._choose_harness(_App(False), "claude"))


def test_choose_harness_never_taken_fails():
    import asyncio

    with pytest.raises(SandboxError, match="did not switch"):
        asyncio.run(cli._choose_harness(_App(True, waits_ok=False), "claude"))


class _LookApp:
    """Stands in for a launched sandbox; records what ``_look`` asks of it."""

    def __init__(self, root):
        from types import SimpleNamespace

        self.paths = SimpleNamespace(work=root)
        self.sends = []

    async def send(self, text, *, folder=None, timeout=10.0):
        self.sends.append({"text": text, "folder": folder, "timeout": timeout})
        return "s1", "t1"

    async def wait_turn_done(self, turn_id, *, timeout=10.0):
        self.sends[-1]["turn_timeout"] = timeout
        return "normal"

    async def screenshot(self, path):
        path.write_bytes(b"png")
        return path

    async def text(self):
        return "page"

    def errors(self):
        return []


@pytest.mark.parametrize("real", [False, True])
def test_look_gives_the_send_the_turn_timeout(monkeypatch, tmp_path, real):
    # A real harness can take well over the default 10 s to create its
    # session before Bridge records the user message; the send waits as
    # long as the turn may.
    import asyncio
    import contextlib

    app = _LookApp(tmp_path)

    @contextlib.asynccontextmanager
    async def launch(**_kw):
        yield app

    async def chosen(_app, _harness):
        return None

    monkeypatch.setattr(cli.Sandbox, "launch", launch)
    monkeypatch.setattr(cli, "_choose_harness", chosen)
    argv = ["look", "--send", "hi"] + (["--real", "--folder", str(tmp_path)] if real else [])
    args = cli.build_parser().parse_args(argv)
    result = asyncio.run(cli._look(args, tmp_path / "out"))
    assert result["turn"]["ended"] == "normal"
    assert getattr(app, "expect_harness", None) == ("claude" if real else None)
    wait = cli._REAL_TURN_TIMEOUT if real else cli._FAKE_TURN_TIMEOUT
    assert app.sends == [
        {"text": "hi", "folder": tmp_path, "timeout": wait, "turn_timeout": wait}
    ]
