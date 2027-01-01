"""The Deck in the real window (ON-039): deck.js draws what bridge/deck.py says, as page elements and as a picture."""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

from tests.e2e.test_scenarios import _helper_of, _pane, _says, _unseen, repo  # noqa: F401 (a fixture)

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
        sid, tid = await app.send("ask fake-1: long", folder=app.paths.work)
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


def test_deck_shows_who_works_and_who_reviews(app, run, repo):
    """The whole time: the helper at work, the second model that reads its changes, and the chat that waits."""

    async def scenario():
        sid, tid = await app.send("Use fake-1 for this and have fake-2 review it.", folder=repo)
        await app.wait_turn_done(tid)
        _, tid = await app.send("work fake-1 + fake-2: Write 30 lines, slowly for 2 s. The review waits for 2 s.\npytest -q")
        await app.wait_turn_done(tid)
        await _open_deck(app)
        await _says(app, _seat(sid), "Waiting for fake-1", timeout=1.5)
        worker = await _helper_of(app, sid)  # one of an earlier test may still have a seat
        await _says(app, _seat(worker), "fake-1", "Working", "Editing worked.txt")
        find = f"Array.from(window.__bridge.store.sessions.values()).find((s) => s.helper?.reviews === {json.dumps(worker)})?.session_id"
        reviewer = await app.wait_until(find)
        await _says(app, _seat(reviewer), "fake-2", "Working", "Reading worked.txt")
        await _says(app, _seat(worker), "Waiting for fake-2")
        await _says(app, _seat(sid), "Waiting for fake-1")
        await _says(app, f"{DECK} .deck-messages", "Review these changes")
        await _says(app, _seat(worker), "Report sent")
        await _says(app, _seat(reviewer), "Report sent")
        await _state_is(app, sid, "done")
        await _says(app, f"{DECK} .deck-messages", "it does not say when", "Done: Another model reviewed your changes.")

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
        sid, tid = await app.send(f"ask fake-1 to check this. {hostile}", folder=app.paths.work)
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


def test_deck_counts_subagents_in_the_picture_too(app, run):
    """Nobody moves when a subagent comes, so the ship is not drawn anew. Its number still has to change."""

    async def scenario():
        await _open_deck(app)
        await _show(app, "still", "working")
        picture = "document.querySelectorAll('#deck-view canvas')[1].toDataURL()"
        without = await app.eval(picture)
        worker = {"id": "t:a:1", "session": "a", "kind": "subagent", "of": "s:a", "folder": "C:/dev/harbor", "harness": "claude", "model": "", "title": "Count", "state": "working", "doing": "x", "fresh": False, "round": "", "seq": 1, "since": 0}
        change = {"seq": 2, "full": False, "agents": [worker], "gone": [], "messages": []}
        await app.eval(f"window.__bridge.deckCtrl.demo({json.dumps(change)})")
        assert await app.eval(picture) != without
        await app.eval(f"window.__bridge.deckCtrl.demo({json.dumps({**change, 'seq': 3, 'agents': [], 'gone': ['t:a:1']})})")
        assert await app.eval(picture) == without

    run(scenario())


def test_deck_passes_nothing_while_it_is_not_looked_at(app, run):
    async def scenario():
        await _open_deck(app)
        await _show(app, "full", "done")
        base = {"ts": 1, "from_name": "GLM", "to_name": "One", "from_harness": "vibe", "to_harness": "claude", "text": "x", "session": "a", "seq": 1}
        to_chat = {**base, "id": 5, "kind": "report", "from": "s:h", "to": "s:a"}
        to_subagent = {**base, "id": 6, "kind": "task", "from": "s:a", "to": "t:a:1"}

        async def tell(*messages) -> int:
            await app.eval(f"window.__bridge.deckCtrl.demo({json.dumps({'seq': 2, 'full': False, 'agents': [], 'gone': [], 'messages': list(messages)})})")
            return await app.eval("window.__bridge.deckCtrl.onTheWay()")

        assert await tell(to_chat) == 1
        await _show(app, "full", "done")
        assert await tell(to_subagent) == 0  # it has no seat, so there is no way to it
        await app.eval("Object.defineProperty(document, 'hidden', { configurable: true, get: () => true })")
        try:
            for _ in range(5):
                await tell(to_chat)
        finally:
            await app.eval("delete document.hidden")
        assert await app.eval("document.hidden") is False and await tell() == 0

    run(scenario())


def test_deck_forgets_a_deleted_chat(app, run):
    async def scenario():
        await _open_deck(app)
        count = "document.querySelectorAll('#deck-view .deck-msg').length"
        before = await app.eval(count)  # of the tests before this one
        await app.eval("window.__bridge.actions.showWorkspace()")
        sid, tid = await app.send("perm", folder=app.paths.work)
        await _open_deck(app)
        await _state_is(app, sid, "needs_you")
        await _says(app, f"{DECK} .deck-you", "1 needs you")
        await app.wait_until(f"{count} === {before + 1}")
        await app.eval(f"(async () => {{ const {{ ws }} = window.__bridge.actions; await ws.call('stop', {{ session: {json.dumps(sid)} }}); await ws.call('delete_session', {{ session: {json.dumps(sid)} }}); }})()")
        await app.wait_until(f"{count} === {before}")
        await _unseen(app, _seat(sid))

    run(scenario())


# ---- a look of one's own ----


def _png(path: Path, color: tuple[int, int, int], size: int = 64) -> None:
    """A picture of one colour, with a dark lower half, which is its front."""
    dark = tuple(c // 3 for c in color)
    rows = b"".join(b"\0" + bytes(color if y < size // 2 else dark) * size for y in range(size))
    parts = [(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)), (b"IDAT", zlib.compress(rows)), (b"IEND", b"")]
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d)) for k, d in parts))


def _write_look(data: Path, name: str, title: str) -> None:
    folder = data / "looks" / name
    folder.mkdir(parents=True, exist_ok=True)
    _png(folder / "ship.png", (0, 150, 60))
    _png(folder / "robot.png", (200, 60, 200))
    look = {
        "name": title, "picture": "ship.png", "size": [1000, 700], "crew_size": 90, "crew": {"fake": "robot.png", "you": "robot.png"},
        "areas": [{"seats": [{"at": [260, 200], "plate": [260, 280]}, {"at": [530, 200], "plate": [530, 280]}, {"at": [800, 200], "works": "left", "plate": [800, 280]}]}],
        "you": {"at": [500, 550], "plate": [620, 550]},
    }  # fmt: skip
    (folder / "look.json").write_text(json.dumps(look), encoding="utf-8")


async def _choose_look(app, name: str) -> None:
    await app.eval(f"(() => {{ const s = document.querySelector('#deck-view .deck-look select'); s.value = {json.dumps(name)}; s.dispatchEvent(new Event('change')); }})()")


def test_deck_with_a_look_of_ones_own(app, run):
    """The seats move to the look's places. Every name, state and question stays, also when the look is broken."""

    async def scenario():
        _write_look(app.paths.data, "Green ship", "A green ship")
        _write_look(app.paths.data, "Broken", "A broken ship")
        (app.paths.data / "looks" / "Broken" / "robot.png").unlink()
        _write_look(app.paths.data, "No picture", "Text for a ship")
        (app.paths.data / "looks" / "No picture" / "ship.png").write_text("this is no picture", encoding="utf-8")
        done, tid = await app.send("hi", folder=app.paths.work)
        await app.wait_turn_done(tid)
        asks, tid = await app.send("perm", folder=app.paths.work)
        await _open_deck(app)
        await _state_is(app, asks, "needs_you")
        look = "document.querySelector('#deck-view .deck-stage').dataset.look"
        try:
            await _says(app, f"{DECK} .deck-look", "Bridge's own", "A green ship", "Broken")
            await _choose_look(app, "Green ship")
            await app.wait_until(f"{look} === 'Green ship'")
            for sid, state, words in ((done, "done", ("Done",)), (asks, "needs_you", ("Needs you", "Wants to run: git push origin main"))):
                await _state_is(app, sid, state)
                await _says(app, _seat(sid), *words)
            # The first seat of the look, far enough from its edge that no plate is moved in to stay whole: its plate is 80 below it, and the figure can be clicked too.
            places = await app.eval(
                f"[{json.dumps(done)}, {json.dumps(asks)}].map((sid) => {{ const b = document.querySelector(`#deck-view .deck-seat[data-agent='s:${{sid}}']`); const [p, f] = [b, b.querySelector('.deck-spot')].map((e) => e.getBoundingClientRect()); "
                "return [p.x + p.width / 2, p.y + p.height / 2, f.x + f.width / 2, f.y + f.height / 2, f.width]; })"
            )
            (px, py, fx, fy, size), (qx, _qy, gx, gy, _) = sorted(places)
            k = size / 90
            assert abs(px - fx) < 2 and abs(py - fy - 80 * k) < 2 and abs(gx - fx - 270 * k) < 2 and abs(gy - fy) < 2 and abs(qx - gx) < 2
            ground = await app.eval("getComputedStyle(document.querySelector('#deck-view .deck-area')).backgroundColor")
            assert ground.startswith("rgba(8, 10, 13"), ground  # the ship may be light, and names must be readable on it
            green = await app.eval("Array.from(document.querySelector('#deck-view canvas').getContext('2d').getImageData(20, 60, 1, 1).data)")
            assert green[1] > 100 > green[0], green  # the picture is there, and drawn on a page that may read it

            await app.eval("location.reload()")  # the choice is a setting
            await app.wait_until("!!(window.__bridge && window.__bridge.boot && window.__bridge.boot.ok && window.__bridge.deckCtrl)")
            await _open_deck(app)
            await app.wait_until(f"{look} === 'Green ship'")
            await _state_is(app, asks, "needs_you")

            for name, why in (("Broken", "robot.png"), ("No picture", "ship.png")):
                await _choose_look(app, name)
                await app.wait_until(f"{look} === ''")
                await _says(app, f"{DECK} .deck-look-problem", "cannot be shown", why)
                await _state_is(app, asks, "needs_you")
                await _says(app, _seat(asks), "Needs you")
            await _choose_look(app, "Green ship")
            await app.wait_until(f"{look} === 'Green ship' && document.querySelector('#deck-view .deck-look-problem').textContent === ''")
            await app.click(f"{_seat(done)} .deck-spot")
            await app.wait_until(f"document.querySelector({json.dumps(DECK)}).hidden && !!document.querySelector({json.dumps(_pane(done))})")
        finally:
            await app.eval("window.__bridge.actions.ws.call('save_settings', { patch: { deck_look: '' } }).then(() => window.__bridge.actions.loadSettings())")

    run(scenario())
