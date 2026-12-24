"""The Deck in the real window (ON-039): deck.js draws what bridge/deck.py says, as page elements and as a picture."""
from __future__ import annotations

import json

import pytest

from tests.e2e.test_scenarios import _pane, _says, _unseen

pytestmark = pytest.mark.e2e

DECK = "#deck-view"


def _seat(session: str) -> str:
    return f"{DECK} .deck-seat[data-agent={json.dumps('s:' + session)}]"


async def _open_deck(app) -> None:
    # The page follows the store on the next frame, so the last test's deck may still be on the screen.
    await app.wait_until(f"(window.__bridge.store.view === 'deck') === !document.querySelector({json.dumps(DECK)}).hidden")
    if await app.eval("window.__bridge.store.view !== 'deck'"):
        await app.click("#btn-nav-deck")
    await app.wait_until(f"(() => {{ const d = document.querySelector({json.dumps(DECK)}); return !d.hidden && d.dataset.ready === 'true'; }})()")


async def _agent(app, session: str) -> dict:
    return await app.eval(f"window.__bridge.deckCtrl.agents().find((a) => a.id === {json.dumps('s:' + session)}) || null")


async def _state_is(app, session: str, state: str, timeout: float = 10.0) -> None:
    await app.wait_until(f"document.querySelector({json.dumps(_seat(session))})?.dataset.state === {json.dumps(state)}", timeout=timeout)


@pytest.fixture(autouse=True)
def _back_to_the_chats(app, run, fresh_pane):
    """No chat of an earlier test is on the deck, and each test starts at the panes."""

    async def clean() -> None:
        await app.eval(
            "(async () => { const { ws } = window.__bridge.actions; for (const s of window.__bridge.store.sessions.values()) if (s.state !== 'stopped') await ws.call('stop', { session: s.session_id }); })()"
        )
        await app.eval("window.__bridge.actions.showWorkspace()")

    run(clean())
    yield
    run(app.eval("window.__bridge.actions.showWorkspace()"))


def test_deck_shows_a_working_chat_and_its_helper(app, run):
    async def scenario():
        sid, tid = await app.send("ask fake-1 long", folder=app.paths.work)
        await _open_deck(app)
        await _says(app, _seat(sid), "work", "fake-1", "Waiting for fake-1", "Working")
        helper = await app.wait_until("Array.from(document.querySelectorAll('#deck-view .deck-seat[data-kind=helper]')).map((e) => e.dataset.agent.slice(2))[0]")
        await _says(app, _seat(helper), "fake-1", "Writing")
        await _says(app, f"{DECK} .deck-counts", "2 working")
        await _says(app, f"{DECK} .deck-messages", "Hand-over", "long")
        assert await app.wait_turn_done(tid) == "normal"
        await _state_is(app, sid, "done")
        await _says(app, _seat(helper), "Report sent")
        await _says(app, f"{DECK} .deck-messages .deck-msg:first-child", "Report", "chunk 1 chunk 2", "fake-1", "work")
        await _says(app, f"{DECK} .deck-counts", "2 done", "0 working")

    run(scenario())


def test_deck_needs_you_and_the_count_jumps_there(app, run):
    async def scenario():
        sid, tid = await app.send("perm", folder=app.paths.work)
        await _open_deck(app)
        await _state_is(app, sid, "needs_you")
        await _says(app, _seat(sid), "Needs you", "Wants to run: git push origin main")
        await _says(app, f"{DECK} .deck-count[data-count=needs_you]", "1 needs you")
        await app.click(f"{DECK} .deck-count[data-count=needs_you]")
        request = await app.wait_request(tid)
        card = f"{_pane(sid)} .req-card[data-request-id={json.dumps(request['request_id'])}]"
        await app.wait_until(f"document.querySelector({json.dumps(DECK)}).hidden && !!document.querySelector({json.dumps(card)})")
        await app.click_text("Allow", within=card)
        assert await app.wait_turn_done(tid) == "normal"
        await _open_deck(app)
        await _state_is(app, sid, "done")
        await _says(app, f"{DECK} .deck-messages", "You", "Allowed")
        await _unseen(app, f"{DECK} .deck-count[data-count=needs_you]")

    run(scenario())


def test_deck_click_opens_the_chat(app, run):
    async def scenario():
        first, tid = await app.send("hi", folder=app.paths.work)
        await app.wait_turn_done(tid)
        second, tid = await app.send("hello", folder=app.paths.work)
        await app.wait_turn_done(tid)
        await _open_deck(app)
        await _state_is(app, second, "done")
        await app.click(_seat(first))
        await app.wait_until(f"document.querySelector({json.dumps(DECK)}).hidden && !!document.querySelector({json.dumps(_pane(first))})")

    run(scenario())


def test_deck_text_is_text(app, run):
    async def scenario():
        hostile = "<img src=x onerror='window.__deckhit = 1'><b>bold</b> " + "x" * 5000
        sid, tid = await app.send(f"ask fake-1 {hostile}", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        await app.eval(f"window.__bridge.actions.renameSession({json.dumps(sid)}, '<i>title</i>')")
        await _open_deck(app)
        await _says(app, _seat(sid), "<i>title</i>")
        await _says(app, f"{DECK} .deck-messages", "<img src=x")
        assert await app.eval("document.querySelectorAll('#deck-view img, #deck-view i, #deck-view b').length") == 0
        assert await app.eval("window.__deckhit === undefined")
        seat, stage = await app.box(_seat(sid)), await app.box(f"{DECK} .deck-stage")
        assert seat["x"] >= stage["x"] - 1 and seat["x"] + seat["width"] <= stage["x"] + stage["width"] + 1

    run(scenario())


def test_deck_after_a_gap_and_a_reload(app, run):
    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        await app.wait_turn_done(tid)
        await _open_deck(app)
        await _state_is(app, sid, "done")
        # A change that skips a number, as after a lost one: the window asks for the whole list again.
        await app.eval("window.__bridge.deckCtrl.frame({ type: 'deck', seq: 99999, full: false, agents: [], gone: [" + json.dumps("s:" + sid) + "], messages: [] })")
        await _state_is(app, sid, "done")
        _, tid = await app.eval(f"(async () => {{ const s = window.__bridge.store.sessions.get({json.dumps(sid)}); await window.__bridge.actions.ws.call('send', {{ session: s.session_id, incarnation: s.incarnation, blocks: [{{ type: 'text', text: 'long' }}] }}); return [1, 2]; }})()")
        await _state_is(app, sid, "working")
        await app.eval("location.reload()")
        await app.wait_until("!!(window.__bridge && window.__bridge.boot && window.__bridge.boot.ok && window.__bridge.deckCtrl)")
        await _open_deck(app)
        await _state_is(app, sid, "done", timeout=8.0)

    run(scenario())


def test_deck_done_stays_bright_while_only_the_deck_is_looked_at(app, run):
    async def scenario():
        sid, tid = await app.send("long", folder=app.paths.work)
        await _open_deck(app)
        await app.wait_turn_done(tid)
        await _state_is(app, sid, "done")
        bright = f"document.querySelector({json.dumps(_seat(sid))})?.dataset.fresh"
        assert await app.eval(bright) == "true"
        await app.eval("new Promise((r) => setTimeout(() => r(true), 700))")
        assert await app.eval(bright) == "true"
        await app.click(_seat(sid))
        await app.wait_until(f"document.querySelector({json.dumps(DECK)}).hidden")
        await _open_deck(app)
        await app.wait_until(f"{bright} === 'false'")

    run(scenario())


# ---- the picture ----


def _made_up(state: str, messages: tuple = ()) -> str:
    """A list of the feed with a chat and its helper, both in this state."""
    base = {"folder": "C:/dev/harbor", "harness": "claude", "model": "Opus 5.6", "state": state, "doing": "x", "fresh": False, "round": "", "seq": 1, "since": 0}
    agents = [{**base, "id": "s:a", "session": "a", "kind": "chat", "title": "One", "of": None}, {**base, "id": "s:h", "session": "h", "kind": "helper", "title": "GLM", "of": "s:a", "harness": "vibe"}]
    return json.dumps({"seq": 1, "full": True, "agents": agents, "messages": list(messages)})


async def _frames_in(app, seconds: float) -> int:
    before = await app.eval("window.__bridge.deckCtrl.frames()")
    await app.eval(f"new Promise((r) => setTimeout(() => r(true), {int(seconds * 1000)}))")
    return await app.eval("window.__bridge.deckCtrl.frames()") - before


async def _show(app, motion: str, state: str) -> None:
    await app.eval(f"(() => {{ const d = window.__bridge.deckCtrl; d.setMotion({json.dumps(motion)}); d.demo({_made_up(state)}); }})()")


def test_deck_stands_still_without_the_chip(app, run):
    async def scenario():
        await _open_deck(app)
        await _show(app, "still", "working")
        assert await _frames_in(app, 0.2) <= 1
        assert await _frames_in(app, 0.8) == 0  # a chat works, and nothing moves
        before = await app.eval("window.__bridge.deckCtrl.frames()")
        await _show(app, "still", "done")
        assert await app.eval("window.__bridge.deckCtrl.frames()") > before  # but a change is drawn
        drawn = await app.eval("(() => { const c = document.querySelector('#deck-view canvas'); return !!c && c.width > 100 && c.height > 100; })()")
        assert drawn

    run(scenario())


def test_deck_moves_only_while_something_moves(app, run):
    async def scenario():
        await _open_deck(app)
        await _show(app, "full", "working")
        calm = await _frames_in(app, 1.0)
        now = "[window.__bridge.store.view, document.hidden, window.__bridge.deckCtrl.motion(), window.__bridge.deckCtrl.agents().map((a) => a.id + ' ' + a.state).join()]"
        assert 5 <= calm <= 14, f"{calm} frames, not ten a second: {await app.eval(now)}"
        message = {"id": 5, "ts": 1, "kind": "report", "from": "s:h", "to": "s:a", "from_name": "GLM", "to_name": "One", "from_harness": "vibe", "to_harness": "claude", "text": "x", "session": "a", "seq": 1}
        await app.eval(f"window.__bridge.deckCtrl.demo({{ seq: 2, full: false, agents: [], gone: [], messages: [{json.dumps(message)}] }})")
        assert await _frames_in(app, 1.0) > calm + 4  # twenty-five while something is passed
        await _show(app, "full", "done")
        await _frames_in(app, 4.0)  # the capsule arrives
        assert await _frames_in(app, 1.0) == 0
        await _show(app, "full", "needs_you")
        assert await _frames_in(app, 0.6) > 2
        await app.eval("window.__bridge.actions.showWorkspace()")
        await _frames_in(app, 0.3)
        assert await _frames_in(app, 0.8) == 0

    run(scenario())
