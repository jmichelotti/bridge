"""Page-side helpers of the sandbox driver: key codes and desktop stubs (ON-025)."""

from __future__ import annotations

import json

import pytest

from bridge.testkit import _page


def test_enter_types_a_carriage_return_so_it_submits_like_a_user():
    down, up = _page.key_events("Enter", 0)
    assert down == {
        "type": "keyDown",
        "modifiers": 0,
        "key": "Enter",
        "code": "Enter",
        "windowsVirtualKeyCode": 13,
        "nativeVirtualKeyCode": 13,
        "text": "\r",
        "unmodifiedText": "\r",
    }
    assert up["type"] == "keyUp" and "text" not in up


@pytest.mark.parametrize(
    ("key", "code", "vk"),
    [
        ("Escape", "Escape", 27),
        ("Tab", "Tab", 9),
        ("Backspace", "Backspace", 8),
        ("ArrowUp", "ArrowUp", 38),
        ("ArrowDown", "ArrowDown", 40),
        ("ArrowLeft", "ArrowLeft", 37),
        ("ArrowRight", "ArrowRight", 39),
    ],
)
def test_named_keys_without_text_are_raw_key_downs(key, code, vk):
    down, _ = _page.key_events(key, 0)
    assert (down["type"], down["code"], down["windowsVirtualKeyCode"]) == ("rawKeyDown", code, vk)
    assert "text" not in down


def test_single_characters_and_chords():
    down, _ = _page.key_events("b", 0)
    assert (down["code"], down["windowsVirtualKeyCode"], down["text"]) == ("KeyB", 66, "b")
    down, _ = _page.key_events("1", 0)
    assert (down["code"], down["windowsVirtualKeyCode"]) == ("Digit1", 49)
    # A Control chord types nothing; Shift alone still types.
    mask = _page.modifier_mask(["Control", "Shift"])
    assert mask == 2 | 8
    down, up = _page.key_events("b", mask)
    assert down["type"] == "rawKeyDown" and "text" not in down and up["modifiers"] == 10
    down, _ = _page.key_events("B", _page.modifier_mask(["Shift"]))
    assert down["text"] == "B"


def test_modifier_bits_and_unknown_names():
    assert [_page.modifier_mask([m]) for m in ("Alt", "Control", "Meta", "Shift")] == [1, 2, 4, 8]
    with pytest.raises(ValueError, match="modifier"):
        _page.modifier_mask(["Hyper"])
    with pytest.raises(ValueError, match="key"):
        _page.key_events("NotAKey", 0)


def test_default_returns_and_stub_script():
    returns = _page.default_returns("C:\\a b é\\work")
    assert returns["pick_folder"] == "C:\\a b é\\work"
    assert returns["confirm"] is True and returns["prompt"] is None
    assert "alert" not in returns  # alert returns undefined
    assert set(returns) | {"alert"} == _page.STUB_NAMES
    script = _page.stub_script(returns)
    assert json.dumps(returns, ensure_ascii=False) in script
    assert json.dumps(list(_page.API_STUBS)) in script


def test_scripts_quote_selectors_and_text():
    nasty = 'a"b\\c\'d'
    assert json.dumps(nasty) in _page.aim(nasty)
    assert json.dumps(nasty) in _page.mark_text(nasty, None, "1")
    assert json.dumps(nasty) in _page.query_text(nasty)
