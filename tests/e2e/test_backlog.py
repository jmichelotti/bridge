"""The Backlog in the real window: what is typed there, what is deleted there, and what is left of it after a new start (ON-049)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest

pytestmark = pytest.mark.e2e

BODY = ".backlog-body-textarea"
QUICK = ".backlog-quick-add-input"


@pytest.fixture(autouse=True)
def back_to_panes(app, run) -> Iterator[None]:
    yield
    run(app.eval("(() => { const { actions } = window.__bridge; if (window.__call) actions.ws.call = window.__call; if (window.__later) window.setTimeout = window.__later; actions.showWorkspace(); })()"))


def _row(item: str) -> str:
    return f'.backlog-item-row[data-item-id="{item}"]'


async def _call(app: Any, op: str, **params: Any) -> dict[str, Any]:
    return await app.eval(f"window.__bridge.actions.ws.call({json.dumps(op)}, {json.dumps(params)})")


async def _make(app: Any, title: str, **more: Any) -> str:
    made = await _call(app, "backlog_create", title=title, folder=str(app.paths.work), **more)
    return made["item"]["id"]


async def _open(app: Any, *items: str) -> None:
    await app.eval("window.__bridge.actions.openBacklogView()")
    for item in items:
        await app.wait_until(f"!!document.querySelector({json.dumps(_row(item))})")


async def _refuse(app: Any, op: str) -> None:
    """Bridge refuses this until `_allow`, as with a full disk."""
    await app.eval(
        "(() => { const ws = window.__bridge.actions.ws; window.__call ??= ws.call; "
        f"ws.call = (o, ...rest) => o === {json.dumps(op)} ? Promise.reject(new Error('the disk is full')) : window.__call.call(ws, o, ...rest); }})()"
    )


async def _hold(app: Any, op: str) -> None:
    """These wait until `_let_go`, as they do while Bridge starts a chat."""
    await app.eval(
        "(() => { const ws = window.__bridge.actions.ws; window.__call ??= ws.call; window.__held = []; "
        f"ws.call = (o, ...rest) => o !== {json.dumps(op)} ? window.__call.call(ws, o, ...rest) : "
        "new Promise((yes, no) => window.__held.push((refuse) => refuse ? no(new Error('the disk is full')) : window.__call.call(ws, o, ...rest).then(yes, no))); })()"
    )


async def _let_go(app: Any, *, refuse: bool = False) -> None:
    await app.wait_until("window.__held.length > 0")
    await app.eval(f"(() => {{ window.__held.shift()({json.dumps(refuse)}); }})()")
    await asyncio.sleep(0.1)


async def _save(app: Any, text: str) -> None:
    await app.fill(BODY, text)
    await app.eval("(() => { window.__bridge.backlogCtrl.flushPendingSave(); })()")


async def _allow(app: Any) -> None:
    await app.eval("(() => { window.__bridge.actions.ws.call = window.__call; })()")


async def _body(app: Any, item: str) -> str:
    return (await _call(app, "backlog_get", item_id=item))["item"]["body"]


def _is(value: str) -> str:
    return f"document.querySelector('{BODY}').value === {json.dumps(value)}"


def test_a_text_that_cannot_be_saved_is_there_when_its_item_is_opened_again(app, run):
    async def scenario():
        note, other = await _make(app, "A long note", kind="note", body="the old text"), await _make(app, "Another one")
        await _open(app, note, other)
        await app.click(_row(note))
        await app.fill(BODY, "an hour of new thoughts")
        await _refuse(app, "backlog_update")
        await app.click(_row(other))
        await app.wait_until(_is(""))
        await app.wait_text("the disk is full")
        assert await app.eval("window.__bridge.wouldLose()") == {"what": "a text in the Backlog that could not be saved", "passing": False}

        await app.click(_row(note))
        await app.wait_until(_is("an hour of new thoughts"))
        await app.wait_until("document.querySelector('.backlog-save-status').textContent === 'Save failed'")
        assert await _body(app, note) == "the old text"

        await _allow(app)
        await app.click(_row(other))
        await app.click(_row(note))
        await app.wait_until("document.querySelector('.backlog-save-status').textContent === 'Saved'")
        assert await _body(app, note) == "an hour of new thoughts"
        assert (await app.eval("window.__bridge.wouldLose()") or {}).get("passing") is not False

    run(scenario())


def test_a_text_that_could_not_be_saved_is_saved_later_by_itself(app, run):
    async def scenario():
        note, other = await _make(app, "Left alone", kind="note"), await _make(app, "Yet another")
        await _open(app, note, other)
        await app.eval("(() => { const real = window.setTimeout; window.__later = real; window.setTimeout = (fn, ms, ...rest) => real(fn, ms === 10000 ? 200 : ms, ...rest); })()")
        await app.eval("document.querySelectorAll('.toast').forEach((t) => t.remove())")
        await app.click(_row(note))
        await app.fill(BODY, "written while the disk was full")
        await _refuse(app, "backlog_update")
        await app.click(_row(other))
        await app.wait_text("the disk is full")
        await asyncio.sleep(0.7)  # it has tried again in vain
        assert await app.eval("document.querySelectorAll('.toast').length") == 1  # and has not said so each time
        await _allow(app)
        for _ in range(50):
            if await _body(app, note):
                break
            await asyncio.sleep(0.1)
        assert await _body(app, note) == "written while the disk was full"

    run(scenario())


def test_a_save_that_fails_late_does_not_bring_an_older_text_back(app, run):
    async def scenario():
        note = await _make(app, "Saved twice", kind="note")
        await _open(app, note)
        await app.click(_row(note))
        await app.eval(
            "(() => { const ws = window.__bridge.actions.ws; window.__call ??= ws.call; let first = true; "
            "ws.call = (o, ...rest) => { if (o !== 'backlog_update' || !first) return window.__call.call(ws, o, ...rest); "
            "first = false; return new Promise((_, no) => { window.__fail = () => no(new Error('too late')); }); }; })()"
        )
        for text in ("one", "one and two"):
            await _save(app, text)
        await app.wait_until("document.querySelector('.backlog-save-status').textContent === 'Saved'")
        await app.eval("window.__fail()")
        await asyncio.sleep(0.2)
        assert await app.text(".backlog-save-status") == "Saved"
        await app.eval("window.__bridge.backlogCtrl.flushPendingSave().then(() => true)")
        assert await _body(app, note) == "one and two"
        assert await app.eval(_is("one and two"))

    run(scenario())


def test_what_is_taken_back_while_it_is_saved_is_taken_back_in_bridge_too(app, run):
    async def scenario():
        note = await _make(app, "Second thoughts", kind="note")
        await _open(app, note)
        await app.click(_row(note))
        await _hold(app, "backlog_update")
        for text in ("keep this", "keep this and that"):
            await _save(app, text)
        await app.fill(BODY, "keep this")
        for _ in range(2):
            await _let_go(app)
        await _let_go(app)  # the third, half a second after the last key
        await app.wait_until("document.querySelector('.backlog-save-status').textContent === 'Saved'")
        assert await _body(app, note) == "keep this"

    run(scenario())


def test_a_title_that_failed_and_was_given_up_is_not_unsaved_any_more(app, run):
    async def scenario():
        task = await _make(app, "The old title")
        await _open(app, task)
        await app.click(_row(task))
        await _refuse(app, "backlog_update")
        await app.fill(".backlog-title-input", "A new title")
        await app.press("Tab")
        await app.wait_until("document.querySelector('.backlog-save-status').textContent === 'Save failed'")
        await app.fill(".backlog-title-input", "")
        await app.press("Tab")
        await app.wait_until("document.querySelector('.backlog-title-input').value === 'The old title'")
        assert await app.text(".backlog-save-status") == "Saved"
        assert (await app.eval("window.__bridge.wouldLose()") or {}).get("passing") is not False

        await _hold(app, "backlog_update")  # and one that is given up before it fails
        for text in ("Another new title", ""):
            await app.fill(".backlog-title-input", text)
            await app.press("Tab")
        await _let_go(app, refuse=True)
        assert await app.text(".backlog-save-status") == "Saved"

    run(scenario())


def test_delete_in_the_menu_of_a_row_asks_where_something_would_be_lost(app, run):
    async def scenario():
        note, bare = await _make(app, "Keep me", kind="note", body="a long text"), await _make(app, "Nothing in it")
        await _open(app, note, bare)

        async def delete(item: str) -> None:
            await app.click(f"{_row(item)} .backlog-row-menu-btn")
            await app.click(".backlog-row-menu .row-menu-item.danger")

        await app.stub_desktop({"confirm": False})
        before = len(await app.desktop_calls())
        await delete(note)
        asked = (await app.desktop_calls())[before:]
        assert len(asked) == 1 and "Keep me" in json.dumps(asked)
        await asyncio.sleep(0.3)
        assert await _body(app, note) == "a long text"

        await delete(bare)  # there is nothing to lose
        await app.wait_until(f"!document.querySelector({json.dumps(_row(bare))})")
        assert len(await app.desktop_calls()) == before + 1

        # The row was drawn before there was a text in it, and the text was saved while the Backlog was not to be seen.
        late = await _make(app, "Filled in passing", kind="note")
        await _open(app, late)
        await app.click(_row(late))
        await app.fill(BODY, "pasted in passing")
        await app.eval("window.__bridge.actions.showWorkspace()")
        await app.wait_until(f"window.__bridge.store.backlogItems.find((i) => i.id === {json.dumps(late)}).body === 'pasted in passing'")
        await _open(app, late)
        await delete(late)
        assert len(await app.desktop_calls()) == before + 2

        await app.stub_desktop({"confirm": True})
        await delete(note)
        await app.wait_until(f"!document.querySelector({json.dumps(_row(note))})")

    run(scenario())


def test_a_quick_title_that_is_refused_goes_back_into_its_line(app, run):
    async def scenario():
        await _open(app, await _make(app, "Somebody has to be here"))
        await app.fill(QUICK, "a title I just thought of")
        await _refuse(app, "backlog_create")
        await app.press("Enter")
        await app.wait_text("the disk is full")
        await app.wait_until(f"document.querySelector('{QUICK}').value === 'a title I just thought of'")
        await _allow(app)
        await app.click(QUICK)
        await app.press("Enter")
        await app.wait_until("window.__bridge.store.backlogItems.some((i) => i.title === 'a title I just thought of')")
        await app.wait_until(f"document.querySelector('{QUICK}').value === ''")

        await _hold(app, "backlog_create")  # and two at once
        for title in ("the first", "the second"):
            await app.fill(QUICK, title)
            await app.press("Enter")
        for _ in range(2):
            await _let_go(app, refuse=True)
        await app.wait_until(f"document.querySelector('{QUICK}').value === 'the first; the second'")
        await app.fill(QUICK, "")

    run(scenario())


def test_archived_tasks_do_not_count_for_their_dump(app, run):
    async def scenario():
        dump = await _make(app, "A dump", kind="brain_dump", body="words")
        for title, status in (("done", "done"), ("archived", "archived")):
            await _make(app, title, parent_id=dump, status=status)
        await _open(app, dump)
        await app.wait_until(f"document.querySelector({json.dumps(_row(dump) + ' .backlog-child-count-chip')})?.textContent === '1/1 tasks'")
        await app.click(_row(dump))
        await app.wait_until("document.querySelector('.backlog-children-progress')?.textContent === '1/1 done'")

    run(scenario())


def test_the_page_looks_as_it_did_before_a_new_start(app, run):
    """Its own storage is a new one at every start, because Bridge's address is."""
    looks = (
        "({ theme: document.documentElement.dataset.theme, sidebar: getComputedStyle(document.querySelector('#sidebar')).width, "
        "folded: [...document.querySelectorAll('.backlog-project-section')].map((s) => s.querySelector('.backlog-project-body').hidden) })"
    )

    async def scenario():
        await app.send("say this again", folder=app.paths.work)
        await app.eval("(() => { const h = document.querySelector('#sidebar-splitter'); for (let i = 0; i < 5; i++) h.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })); })()")
        await app.eval("(() => { const s = document.querySelector('#theme-select'); s.value = 'paper'; s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        await _open(app, await _make(app, "Folded away"))
        await app.click(".backlog-project-toggle")
        await app.wait_until("document.querySelector('.backlog-project-body').hidden")
        before = await app.eval(looks)
        assert before["theme"] == "paper" and before["sidebar"] != "256px" and True in before["folded"]
        address = await app.eval("location.origin")
        await asyncio.sleep(0.8)  # it is told in short pauses

        await app.restart()
        assert await app.eval("location.origin") != address
        assert await app.eval("document.documentElement.dataset.theme") == "paper"
        await _open(app)
        await app.wait_until("document.querySelectorAll('.backlog-project-section').length > 0")
        assert await app.eval(looks) == before

        await app.eval("window.__bridge.actions.showWorkspace()")
        await app.click(".composer-textarea")
        await app.press("ArrowUp")
        await app.wait_until("document.querySelector('.composer-textarea').value === 'say this again'")
        await app.fill(".composer-textarea", "")

    run(scenario())
