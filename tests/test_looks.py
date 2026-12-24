"""Looks for the deck (ON-039): a folder with a description and pictures. A bad one is told in a sentence and never raises."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from bridge import looks
from bridge.looks import list_looks, picture, read_look
from bridge.paths import load_settings, save_settings
from tests.test_server import _setup, _ws_call

EXAMPLE = Path(__file__).resolve().parent.parent / "mockups" / "2026-12-23-deck" / "look" / "look.json"


def _make(data: Path, name: str = "Mine", change: dict[str, Any] | None = None, drop: tuple[str, ...] = (), pictures: bool = True) -> Path:
    """The example of the mockups as a look in this data folder, with something changed."""
    folder = data / "looks" / name
    folder.mkdir(parents=True)
    look = json.loads(EXAMPLE.read_text(encoding="utf-8")) | (change or {})
    for key in drop:
        del look[key]
    (folder / "look.json").write_text(json.dumps(look), encoding="utf-8")
    if pictures:
        for file in ("ship.jpg", "claude.png", "codex.png", "opencode.png", "vibe.png", "you.png"):
            (folder / file).write_bytes(b"picture")
    return folder


def test_the_example_is_a_look(tmp_path):
    _make(tmp_path)
    look = read_look(tmp_path, "Mine")
    assert isinstance(look, dict), look
    assert (look["name"], look["title"], look["picture"], look["size"], look["figures_from"]) == ("Mine", "Example: a ship from above", "ship.jpg", [1764, 1293], "above")
    assert look["crew"]["claude"] == {"picture": "claude.png", "back": None, "states": {}}
    assert look["areas"][0]["seats"][0] == {"at": [638, 476], "works": "up", "plate": [638, 300]}
    assert len(look["table"]["seats"]) == 2 and look["you"] == {"at": [582, 648], "faces": "left", "plate": [777, 648]}
    assert list_looks(tmp_path) == [{"name": "Mine", "title": "Example: a ship from above", "problem": ""}]
    assert read_look(tmp_path, "Mine") == look
    (tmp_path / "looks" / "Mine" / "claude.png").write_bytes(b"another picture")
    assert read_look(tmp_path, "Mine")["version"] != look["version"]  # so that the page loads it again


def test_only_the_picture_and_the_seats_must_be_there(tmp_path):
    """The rest has something sensible to fall back on."""
    folder = _make(tmp_path)
    (folder / "look.json").write_text('\ufeff{"picture": "ship.jpg", "size": [1000, 500], "areas": [{"seats": [{"at": [200, 100]}, {"at": [990, 490]}]}]}', encoding="utf-8")
    look = read_look(tmp_path, "Mine")
    assert isinstance(look, dict), look
    [area] = look["areas"]
    assert [s["works"] for s in area["seats"]] == ["up", "up"] and look["title"] == "Mine" and look["table"] is None and look["crew"] == {}
    points = [area["name"], area["box"][:2], area["box"][2:], look["you"]["at"], look["you"]["plate"], *(s["plate"] for s in area["seats"])]
    assert all(0 <= x <= 1000 and 0 <= y <= 500 for x, y in points), points


def test_a_figure_may_have_a_back_and_other_pictures_for_states(tmp_path):
    crew = {"claude": {"picture": "claude.png", "back": "you.png", "states": {"needs_you": "codex.png"}}, "GLM 5.3": "vibe.png"}
    _make(tmp_path, change={"crew": crew, "figures_from": "front"})
    look = read_look(tmp_path, "Mine")
    assert isinstance(look, dict), look
    assert look["crew"] == {"claude": {"picture": "claude.png", "back": "you.png", "states": {"needs_you": "codex.png"}}, "glm 5.3": {"picture": "vibe.png", "back": None, "states": {}}}


SEAT = {"at": [100, 100]}


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"picture": "nothing.png"}, ["nothing.png", "missing"]),
        ({"picture": 5}, ["picture"]),
        ({"picture": "look.json"}, ["look.json", ".png"]),
        ({"picture": "ship.svg"}, ["ship.svg", ".png"]),
        ({"picture": "..\\..\\secret.png"}, ["folder"]),
        ({"picture": "../ship.jpg"}, ["folder"]),
        ({"picture": "C:/Windows/x.png"}, ["folder"]),
        ({"picture": "ship.jpg:other.png"}, ["folder"]),
        ({"picture": ""}, ["picture"]),
        ({"crew": {"claude": "../../a.png"}}, ["claude", "folder"]),
        ({"crew": {"claude": {"picture": "claude.png", "states": {"asleep": "codex.png"}}}}, ["asleep", "needs_you"]),
        ({"crew": {"claude": {"picture": "claude.png", "states": {"done": "no.png"}}}}, ["no.png"]),
        ({"crew": {"claude": ["claude.png"]}}, ["claude"]),
        ({"crew": "claude.png"}, ["crew"]),
        ({"size": [1764]}, ["size"]),
        ({"size": ["1764", 1293]}, ["size"]),
        ({"size": [True, 1293]}, ["size"]),
        ({"size": [1764, 10**400]}, ["size"]),
        ({"dim": 2}, ["dim"]),
        ({"dim": float("nan")}, ["dim"]),
        ({"crew_size": -4}, ["crew_size"]),
        ({"figures_from": "behind"}, ["figures_from", "above", "front"]),
        ({"areas": []}, ["seat"]),
        ({"areas": {}}, ["areas"]),
        ({"areas": [{"seats": []}]}, ["seat"]),
        ({"areas": [5]}, ["area 1"]),
        ({"areas": [{"seats": [SEAT]}, {"seats": [{"at": [5000, 1]}]}]}, ["area 2", "seat 1", "1764"]),
        ({"areas": [{"seats": [{"at": [1, 1], "works": "north"}]}]}, ["works", "left"]),
        ({"areas": [{"seats": [SEAT], "box": [1, 2, 3]}]}, ["box"]),
        ({"areas": [{"seats": [SEAT], "box": [300, 2, 200, 9]}]}, ["box"]),
        ({"areas": [{"seats": [SEAT] * 1000}]}, ["seats"]),
        ({"areas": [{"seats": [SEAT]}] * 1000}, ["areas"]),
        ({"table": {"at": [1, 1], "seats": [SEAT]}}, ["table", "two"]),
        ({"table": 5}, ["table"]),
        ({"you": {"faces": "left"}}, ["you"]),
        ({"you": "here"}, ["you"]),
    ],
)
def test_what_is_wrong_is_said_in_a_sentence(tmp_path, change, words):
    _make(tmp_path, change=change)
    problem = read_look(tmp_path, "Mine")
    assert isinstance(problem, str) and problem.endswith(".") and "\n" not in problem and len(problem) < 300, problem
    assert all(w in problem for w in words), problem
    [listed] = list_looks(tmp_path)
    assert listed["problem"] == problem


@pytest.mark.parametrize("text", ["{", "[]", "null", "", "\x00", '{"picture": ', "[" * 100_000])
def test_a_broken_file(tmp_path, text):
    (_make(tmp_path) / "look.json").write_text(text, encoding="utf-8")
    problem = read_look(tmp_path, "Mine")
    assert isinstance(problem, str) and "look.json" in problem


def test_what_is_too_large_or_not_there(tmp_path):
    folder = _make(tmp_path)
    (folder / "look.json").write_bytes(b"\xff\xfe\x00")
    assert "look.json" in read_look(tmp_path, "Mine")
    (folder / "look.json").write_text(" " * (looks.MAX_DESCRIPTION + 1), encoding="utf-8")
    assert "larger" in read_look(tmp_path, "Mine")
    (folder / "look.json").unlink()
    assert "look.json" in read_look(tmp_path, "Mine")
    shutil.copy(EXAMPLE, folder / "look.json")
    with (folder / "claude.png").open("wb") as fh:
        fh.truncate(30 * 1024 * 1024)
    assert "claude.png" in read_look(tmp_path, "Mine") and "20 MB" in read_look(tmp_path, "Mine")


def test_no_look_at_all(tmp_path):
    assert list_looks(tmp_path) == []
    (tmp_path / "looks").mkdir()
    (tmp_path / "looks" / "readme.txt").write_text("x", encoding="utf-8")
    assert list_looks(tmp_path) == []
    outside = _make(tmp_path / "elsewhere")
    for name in ("", ".", "..", "nope", "../elsewhere/looks/Mine", str(outside), "Mine\x00", "readme.txt"):
        assert isinstance(read_look(tmp_path, name), str) and picture(tmp_path, name, "ship.jpg") is None


def test_only_pictures_the_description_names_are_given_out(tmp_path):
    folder = _make(tmp_path)
    (folder / "other.png").write_bytes(b"not named")
    assert picture(tmp_path, "Mine", "ship.jpg") == folder / "ship.jpg"
    for file in ("other.png", "look.json", "..", "", "../Mine/ship.jpg", "SHIP.JPG\x00"):
        assert picture(tmp_path, "Mine", file) is None
    (folder / "ship.jpg").unlink()
    assert picture(tmp_path, "Mine", "claude.png") is None  # a look with something wrong is not shown at all


def test_a_picture_that_leads_out_of_the_folder(tmp_path):
    folder = _make(tmp_path)
    (tmp_path / "secret.png").write_bytes(b"secret")
    (folder / "ship.jpg").unlink()
    try:
        os.symlink(tmp_path / "secret.png", folder / "ship.jpg")
    except OSError:
        pytest.skip("Windows lets this account make no links")
    assert isinstance(read_look(tmp_path, "Mine"), str) and picture(tmp_path, "Mine", "ship.jpg") is None


def test_the_setting(tmp_path):
    assert load_settings(tmp_path)["deck_look"] == ""
    assert save_settings(tmp_path, {"deck_look": "Mine"})["deck_look"] == "Mine"
    for wrong in (5, None, ["Mine"], "x" * 500):
        with pytest.raises(ValueError, match="deck_look"):
            save_settings(tmp_path, {"deck_look": wrong})
    (tmp_path / "settings.json").write_text('{"deck_look": 5}', encoding="utf-8")
    assert load_settings(tmp_path)["deck_look"] == ""


def test_the_window_gets_the_looks_and_their_pictures(tmp_path):
    async def run() -> None:
        app, manager, _ledger, _hooks, data = _setup(tmp_path)
        token = "secret-token"
        folder = _make(data)
        (folder / "secret.txt").write_text("secret", encoding="utf-8")
        _make(data, "Broken", change={"areas": []})
        async with TestClient(TestServer(app)) as client:
            async with client.ws_connect(f"/ws?token={token}") as ws:
                listed, _ = await _ws_call(ws, "looks", "1")
                assert [(x["name"], bool(x["problem"])) for x in listed["result"]["looks"]] == [("Broken", True), ("Mine", False)]
                assert (await _ws_call(ws, "look_get", "2", name="Mine"))[0]["result"]["look"]["picture"] == "ship.jpg"
                assert "seat" in (await _ws_call(ws, "look_get", "3", name="Broken"))[0]["result"]["problem"]
                assert (await _ws_call(ws, "look_get", "4", name=".."))[0]["result"]["problem"]

            good = await client.get(f"/look/Mine/ship.jpg?token={token}")
            assert (good.status, good.headers["Content-Type"], good.headers["X-Content-Type-Options"], await good.read()) == (200, "image/jpeg", "nosniff", b"picture")
            for path, status in (
                ("/look/Mine/ship.jpg", 403), ("/look/Mine/ship.jpg?token=wrong", 403), (f"/look/Mine/secret.txt?token={token}", 404),
                (f"/look/Mine/look.json?token={token}", 404), (f"/look/Broken/ship.jpg?token={token}", 404), (f"/look/Mine/..%2F..%2Fsettings.json?token={token}", 404),
                (f"/look/..%5C/ship.jpg?token={token}", 404), (f"/look/Mine/x/ship.jpg?token={token}", 404),
            ):  # fmt: skip
                assert (await client.get(URL(path, encoded=True))).status == status, path
        await manager.stop_all()

    asyncio.run(run())
