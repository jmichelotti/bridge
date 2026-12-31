"""A triage in the real window (ON-047): the button, what the agent puts down and offers, and what the operator's clicks do then.

The agent is one from the operator's library that runs on the fake harness. A message "tool <name> <json>" calls one of its tools.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest

from tests.vikunja_double import Double

pytestmark = pytest.mark.e2e

AGENT = """---
name: triage
description: Goes through the open tasks.
bridge:
  title: Triage
  harness: fake
  bridge_tools: triage
  starter_prompt: Go through the open tasks with me.
---
Sort and order the tasks.
"""
OFFER = ".offer-card"
LONG = "w" * 500
HOSTILE = f"<img src=x onerror='window.__offerhit = 1'><script>window.__offerhit = 2</script> <b>bold</b> {LONG}"


@pytest.fixture(scope="module")
def there() -> Iterator[Double]:
    double = Double()
    with double.in_thread():
        double.project("Dev")
        yield double


@pytest.fixture(scope="module")
def folders(app, run, there) -> dict[str, str]:
    """Two pinned folders, the source connected, and the agent in the library."""
    made = {name: app.paths.work / name for name in ("demoapp", "tools")}
    for path in made.values():
        path.mkdir()
    saved = {"saved_folders": [{"path": str(path), "collapsed": False} for path in made.values()]}

    async def prepare() -> None:
        await app.eval(f"window.__bridge.actions.saveSettings({json.dumps(saved)}).then(() => true)")
        await app.eval(f"window.__bridge.actions.ws.call('tasks_connect', {json.dumps({'kind': 'vikunja', 'address': there.url, 'key': there.key})}).then(() => true)")
        await app.eval(f"window.__bridge.actions.importBlueprint({json.dumps({'raw_md': AGENT, 'filename': 'triage.md'})}).then(() => true)")

    run(prepare())
    return {name: str(path) for name, path in made.items()}


@pytest.fixture(autouse=True)
def back_to_panes(app, run) -> Iterator[None]:
    yield
    run(app.eval("window.__bridge.actions.showWorkspace()"))


async def _look(app: Any) -> None:
    await app.eval("window.__bridge.actions.ws.call('tasks_look', { again: true }).then(() => true)")


async def _tasks(app: Any, double: Double, *titles: str, text: str = "", tag: str = "") -> list[str]:
    """New tasks over there, once Bridge has them too."""
    made = [double.task(next(iter(double.projects)), title=title, description=text) for title in titles]
    for task in made if tag else []:
        double.label(task, tag)
    await _look(app)
    await app.wait_until(f"{json.dumps(made)}.every((key) => window.__bridge.store.backlogItems.some((i) => i.outside?.key === key))")
    return made


async def _open_backlog(app: Any) -> None:
    if await app.eval("window.__bridge.store.view !== 'backlog'"):
        await app.click("#btn-nav-backlog")
    await app.wait_until("!document.querySelector('#backlog-view').hidden")


async def _chats(app: Any) -> list[str]:
    """The triage chats that are there, the newest first."""
    return await app.eval(
        "[...window.__bridge.store.sessions.values()].filter((s) => s.blueprint?.id === 'library:triage').sort((a, b) => b.created_at - a.created_at).map((s) => s.session_id)"
    )


async def _triage(app: Any, folder: str) -> str:
    """The triage chat, alone in the first pane. It is started if there is none."""
    chats = await _chats(app)
    if not chats:
        start = {"blueprint_id": "library:triage", "folder": folder, "harness": "fake", "options": {}, "auto_send": True}
        await app.eval(f"window.__bridge.actions.launchBlueprint({json.dumps(start)}, {{ placement: 'current' }}).then(() => true)")
        chats = await _chats(app)
    await app.eval(f"(window.__bridge.actions.openSessionInFocusedPane({json.dumps(chats[0])}), true)")
    await app.wait_until(f"!!document.querySelector('.pane[data-session={json.dumps(chats[0])}] .composer-textarea')")
    return chats[0]


async def _tool(app: Any, chat: str, name: str, **args: Any) -> str:
    """The agent calls one of its tools. What it is told is what comes back."""
    is_idle = f"window.__bridge.store.sessions.get({json.dumps(chat)})?.state === 'idle'"
    await app.wait_until(is_idle)
    done = sum(rec["kind"] == "turn_done" for rec in await app.records(chat))
    blocks = [{"type": "text", "text": f"tool {name} {json.dumps(args)}"}]
    await app.eval(f"(() => {{ const s = window.__bridge.store.sessions.get({json.dumps(chat)}); return window.__bridge.actions.ws.call('send', {{ session: s.session_id, incarnation: s.incarnation, blocks: {json.dumps(blocks)} }}).then(() => true); }})()")
    for _ in range(200):
        records = await app.records(chat)
        if sum(rec["kind"] == "turn_done" for rec in records) > done:
            await app.wait_until(is_idle)
            return next(rec["data"]["output"] for rec in reversed(records) if rec["kind"] == "tool_updated")
        await asyncio.sleep(0.05)
    raise AssertionError((name, records[-3:]))


def _box(title: str, kind: str = OFFER) -> str:
    """The newest box that names this."""
    return f"[...document.querySelectorAll('{kind}')].filter((b) => b.textContent.includes({json.dumps(title)})).at(-1)"


async def _seen(app: Any, box: str) -> dict[str, Any]:
    """The lines of a box that show, and its buttons."""
    return await app.eval(
        f"(() => {{ const b = {box}; const shows = (e) => e.getClientRects().length > 0; return {{ "
        "lines: [...b.querySelectorAll('.offer-line-text')].filter(shows).map((e) => e.textContent), "
        "buttons: [...b.querySelectorAll('.md-prompt-actions button')].filter(shows).map((e) => e.textContent) }; })()"
    )


async def _launch(app: Any, box: str, send: bool = True) -> str:
    """Launch an offer as it is. The new chat, once it has nothing to do."""
    before = set(await app.eval("[...window.__bridge.store.sessions.keys()]"))
    await _open_sheet(app, box)
    await app.click(".handoff-btn-send" if send else ".handoff-btn-compose")
    await app.wait_until("document.querySelector('#handoff-modal').hidden && window.__bridge.store.view === 'workspace'")
    (new,) = set(await app.eval("[...window.__bridge.store.sessions.keys()]")) - before
    await app.wait_until(f"window.__bridge.store.sessions.get({json.dumps(new)}).state === 'idle'")
    return new


async def _press(app: Any, box: str, label: str) -> None:
    """Click a button of a box with the mouse."""
    await app.eval(f"(() => {{ document.querySelectorAll('[data-try]').forEach((e) => delete e.dataset.try); const b = [...{box}.querySelectorAll('button')].find((e) => e.textContent === {json.dumps(label)}); b.dataset.try = '1'; return true; }})()")
    await app.click("[data-try]")


async def _open_sheet(app: Any, box: str) -> None:
    """The launch sheet of an offer, once the cursor stands on the button that starts it."""
    await _press(app, box, "Launch fresh session…")
    # One after the other: when it fails, it says whether the click was lost or the cursor stands elsewhere.
    await app.wait_until("!document.querySelector('#handoff-modal').hidden")
    await app.wait_until("document.activeElement.classList.contains('handoff-btn-send')")


async def _says(app: Any, box: str, words: str) -> None:
    await app.wait_until(f"{box}?.querySelector('.offer-state')?.textContent.startsWith({json.dumps(words)})")


def _item(title: str) -> str:
    return f"window.__bridge.store.backlogItems.find((i) => i.title === {json.dumps(title)})"


def _row(title: str) -> str:
    return f"[...document.querySelectorAll('.backlog-item-row')].find((r) => r.querySelector('.backlog-item-title').textContent === {json.dumps(title)})"


def test_the_button(app, run, there, folders) -> None:
    async def scenario() -> None:
        await _open_backlog(app)
        await app.click(".triage-main")
        await app.wait_until("!document.querySelector('#blueprint-launch-modal').hidden")  # it asks the first time
        sheet = "#blueprint-launch-modal"
        assert await app.eval(f"document.querySelector('{sheet} h3').textContent") == "Launch Triage"
        await app.fill(f"{sheet} input[type=text]", folders["tools"])
        await app.click(f"{sheet} .modal-actions .btn-primary")
        await app.wait_until(f"document.querySelector('{sheet}').hidden && window.__bridge.store.view === 'workspace'")
        (first,) = await _chats(app)
        await app.wait_until(f"document.querySelector('.pane[data-session={json.dumps(first)}]')?.innerText.includes('Go through the open tasks with me.')")

        # The second click opens the chat that is there.
        await _open_backlog(app)
        await app.click(".triage-main")
        await app.wait_until(f"window.__bridge.store.view === 'workspace' && window.__bridge.store.panes.some((p) => p.session === {json.dumps(first)})")
        assert await _chats(app) == [first]

        # Once that chat has ended, a click starts another one as it was chosen, without asking.
        await app.wait_until(f"window.__bridge.store.sessions.get({json.dumps(first)}).state === 'idle'")
        await app.eval(f"(() => {{ const s = window.__bridge.store.sessions.get({json.dumps(first)}); return window.__bridge.actions.ws.call('stop', {{ session: s.session_id, incarnation: s.incarnation }}).then(() => true); }})()")
        await app.wait_until(f"window.__bridge.store.sessions.get({json.dumps(first)}).state === 'stopped'")
        await _open_backlog(app)
        await app.click(".triage-main")
        await app.wait_until("window.__bridge.store.view === 'workspace'")
        second, _first = await _chats(app)
        folder = await app.eval(f"window.__bridge.store.sessions.get({json.dumps(second)}).folder")
        assert folder == folders["tools"] and await app.eval(f"document.querySelector('{sheet}').hidden")

    run(scenario())


def test_the_backlog_in_its_order(app, run, there, folders) -> None:
    question = HOSTILE[:300]
    lists = "Object.fromEntries([...document.querySelectorAll('.backlog-triage-section')].map((s) => [s.querySelector('h2').textContent, [...s.querySelectorAll('.backlog-item-row')].map((r) => [r.querySelector('.backlog-item-title').textContent, r.querySelector('.backlog-item-put').textContent])]))"

    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        small, export, menu, printer, _idea = await _tasks(app, there, "Forgets the last page", "Speed up the export", "Tidy the menu", "Which printer?", "Look into this")
        await _open_backlog(app)
        await app.wait_until(f"{_row('Which printer?')} && document.querySelector('.backlog-view-switch').hidden")  # nothing is put down yet

        said = await _tool(
            app, chat, "note_tasks", next=[{"task": small, "words": "small"}, {"task": export, "words": f"after {small}, same files"}],
            waiting=[{"task": menu, "words": "the export"}], needs_you=[{"task": printer, "words": question}],
        )  # fmt: skip
        assert said.startswith(f"Do next: {small} (small), {export} (after {small}, same files)")
        await app.wait_until("!document.querySelector('.backlog-view-switch').hidden")
        await app.click_text("In order")
        shown = await app.wait_until(f"document.querySelector('.backlog-triage-section') && {lists}")
        assert shown.pop("Not looked at yet")[0] == ["Look into this", "To sort"]
        assert shown == {
            "Do next": [["Forgets the last page", "To sortsmall"], ["Speed up the export", f"To sortafter {small}, same files"]],
            "Waiting": [["Tidy the menu", "To sortthe export"]],
            "Needs you": [["Which printer?", f"To sort{question}"]],
        }
        # What it wrote is text, and as long as it may be, it stays inside the list.
        assert await app.eval("[window.__offerhit ?? null, document.querySelector('.backlog-item-put').querySelectorAll('img, b, script').length]") == [None, 0]
        assert await app.eval("(() => { const l = document.querySelector('.backlog-list-scroll'); return l.scrollWidth <= l.clientWidth; })()")
        assert await app.eval("[document.querySelectorAll('.backlog-item-row[draggable=true]').length, document.querySelector('.backlog-filter-bar').hidden]") == [0, True]

        there.tasks[export]["title"] = "Speed up the whole export"
        await _look(app)
        await app.wait_until(f"{_row('Speed up the whole export')}?.innerText.includes('changed')")
        assert "changed" not in await app.eval(f"{_row('Forgets the last page')}.innerText")

        await app.click_text("By folder")
        await app.wait_until(f"document.querySelector('.backlog-project-name') && {_row('Look into this')}.draggable")
        assert await app.eval("window.__bridge.store.settings.backlog_view") == "folders"

    run(scenario())


def test_a_sorting(app, run, there, folders) -> None:
    box = _box("One for demoapp", ".sorting-card")

    def _tags(task: str) -> list[str]:
        return [label["title"] for label in there.raw(task)["labels"] or []]

    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        one, two, far = await _tasks(app, there, "One for demoapp", f"Another one {HOSTILE}"[:240], "One for the other computer")
        await _tasks(app, there, "Lies over there", tag="/sample-repo")
        said = await _tool(app, chat, "offer_sorting", folders=[{"folder": "demoapp", "tasks": [one, two]}, {"folder": "sample-repo", "tasks": [far]}])
        assert "Nothing is sorted until the operator clicks it." in said
        text = await app.wait_until(f"{box}?.textContent")
        assert "Sort 3 tasks into folders" in text and "sample-repo (not on this computer)" in text and "<script>" in text
        assert await app.eval(f"[window.__offerhit ?? null, {box}.querySelectorAll('img, script').length]") == [None, 0]
        await asyncio.sleep(0.3)
        assert [_tags(one), _tags(two), _tags(far)] == [[], [], []]

        await _press(app, box, "Sort them")
        await _says(app, box, "Sorted ")
        for _ in range(200):
            if [_tags(one), _tags(two), _tags(far)] == [["/demoapp"], ["/demoapp"], ["/sample-repo"]]:
                break
            await asyncio.sleep(0.05)
        assert [_tags(one), _tags(two), _tags(far)] == [["/demoapp"], ["/demoapp"], ["/sample-repo"]]
        assert await _seen(app, box) == {"lines": [await app.eval(f"{box}.querySelector('.offer-state').textContent")], "buttons": []}

    run(scenario())


def test_from_the_offer_to_the_check(app, run, there, folders) -> None:
    box = _box("Both come from the index.")

    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        one, two = await _tasks(app, there, "Slow search", "Search forgets a word")
        said = await _tool(
            app, chat, "offer_chat", tasks=[one, two], folder="demoapp", prompt="# Objective\n\nMake the search fast.", model="fake-2", effort="high",
            after="187 (same files)", why="Both come from the index.", checked="stands on its own.",
        )  # fmt: skip
        assert said.startswith("Offered (") and "The operator sees it as a box with a launch button." in said
        await app.wait_until(f"!!{box}")
        assert await _seen(app, box) == {
            "lines": [f"demoapp · fake-2, high, through Fake adapter · tasks {one}, {two} · after 187 (same files)", "Both come from the index.", "Checked: stands on its own."],
            "buttons": ["Copy", "Launch fresh session…"],
        }
        before = set(await app.eval("[...window.__bridge.store.sessions.keys()]"))
        assert await app.eval(f"[{_item('Slow search')}.status, {_item('Slow search')}.sessions.length]") == ["backlog", 0]  # an offer changes nothing

        await _open_sheet(app, box)
        filled = "['[data-control=handoff-folder]', '[data-control=handoff-harness]', '[data-option=model]', '[data-option=effort]'].map((s) => document.querySelector(`#handoff-modal ${s}`).value)"
        assert await app.eval(filled) == [folders["demoapp"], "fake", "fake-2", "high"]
        assert await app.eval("document.querySelector('.handoff-prompt-textarea').value") == f"Take Vikunja task {one}.\nTake Vikunja task {two}.\n\n# Objective\n\nMake the search fast."
        await app.press("Enter")
        await app.wait_until("document.querySelector('#handoff-modal').hidden && window.__bridge.store.panes.length === 2")
        (new,) = set(await app.eval("[...window.__bridge.store.sessions.keys()]")) - before
        await _says(app, box, "Started ")
        assert (await _seen(app, box))["buttons"] == ["Copy", "Open chat"]
        await app.wait_until(f"document.querySelector('.pane[data-session={json.dumps(new)}]')?.innerText.includes('echo: Take Vikunja task')")
        for title in ("Slow search", "Search forgets a word"):
            await app.wait_until(f"{_item(title)}.status === 'in_progress' && {_item(title)}.sessions.map((s) => s.session_id).join() === {json.dumps(new)}")

        # Somebody closes the two over there, as the chat would do it.
        there.close(one)
        there.close(two)
        await _look(app)
        await _says(app, box, "Finished ")
        assert (await _seen(app, box))["buttons"] == ["Copy", "Open chat", "Have it checked"]
        turns = sum(rec["kind"] == "user_message" for rec in await app.records(chat))
        await _press(app, box, "Have it checked")
        await app.wait_until(f"{box}.querySelector('.offer-state').textContent.includes('Given to the triage to check')")
        assert (await _seen(app, box))["buttons"] == ["Copy", "Open chat"]
        sent = [rec["data"] for rec in await app.records(chat) if rec["kind"] == "user_message"]
        assert len(sent) == turns + 1 and sent[-1]["origin"] == "report"
        report = sent[-1]["blocks"][0]["text"]
        assert "has finished its tasks:" in report and "Both are done." in report and "echo: Take Vikunja task" in report
        await app.wait_until(f"window.__bridge.store.sessions.get({json.dumps(chat)}).state === 'idle'")

    run(scenario())


def test_offers_that_differ(app, run, there, folders) -> None:
    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        (menu,) = await _tasks(app, there, "Tidy the settings")
        (far,) = await _tasks(app, there, "Fix the other one", tag="/sample-repo")
        await _tool(app, chat, "offer_chat", tasks=[menu], folder="tools", prompt="The first words for the settings.", model="fake-1")
        first = _box("The first words for the settings.")
        await app.wait_until(f"!!{first}")
        assert await _seen(app, first) == {"lines": [f"tools · fake-1, through Fake adapter · task {menu}", "Nobody else has checked this prompt."], "buttons": ["Copy", "Launch fresh session…"]}

        # A new prompt for the same task takes the place of the old one.
        await _tool(app, chat, "offer_chat", tasks=[menu], folder="tools", prompt="Better words for the settings.", model="fake-1", effort="low")
        await _says(app, first, "Replaced by a newer prompt")
        assert (await _seen(app, first))["buttons"] == ["Copy"]

        # The other computer has the folder of this one: it can only be copied here, and that is noted.
        await _tool(app, chat, "offer_chat", tasks=[far], folder="sample-repo", prompt="For the computer over there.", model="fake-1", effort="low")
        there_box = _box("For the computer over there.")
        await app.wait_until(f"!!{there_box}")
        shown = await _seen(app, there_box)
        assert shown["buttons"] == ["Copy"] and shown["lines"][-1] == "sample-repo is not on this computer."
        await _press(app, there_box, "Copy")
        await _says(app, there_box, "Copied ")

        # The same offers stand at their tasks in the Backlog; the one that cannot be launched here has no button there.
        await _open_backlog(app)
        # The page asks for them once more when the Backlog opens. Until the answer is there, the row can still have the button of the one before.
        await app.wait_until(f"{_row('Tidy the settings')}?.querySelector('.backlog-offer-btn')?.textContent === '▶ fake-1, low'")
        assert not await app.eval(f"!!{_row('Fix the other one')}.querySelector('.backlog-offer-btn')")
        # What nobody sees there does not draw the list anew: a click would be lost if its button went under it.
        await app.eval(f"(() => {{ window.__built = {_row('Tidy the settings')}; return true; }})()")
        copied = "window.__bridge.store.backlogOffers.find((o) => o.prompt.endsWith('Better words for the settings.')).state.copied_at"
        await app.eval("window.__bridge.actions.ws.call('offer_copied', { offer: window.__bridge.store.backlogOffers.find((o) => o.prompt.endsWith('Better words for the settings.')).offer }).then(() => true)")
        await app.wait_until(copied)
        await asyncio.sleep(0.2)  # so that the page has drawn it
        assert await app.eval("window.__built.isConnected")
        await app.eval(f"{_row('Tidy the settings')}.scrollIntoView({{ block: 'center' }})")
        await app.click(".backlog-offer-btn")
        await app.wait_until("!document.querySelector('#handoff-modal').hidden")
        assert (await app.eval("document.querySelector('.handoff-prompt-textarea').value")).endswith("Better words for the settings.")
        await app.press("Escape")
        await app.wait_until("document.querySelector('#handoff-modal').hidden")

    run(scenario())


def test_a_chat_with_a_sign_in_its_title(app, run, there, folders) -> None:
    """Its report once cut off the rest of the triage chat for good."""

    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        (task,) = await _tasks(app, there, "Newer types")
        await _tool(app, chat, "offer_chat", tasks=[task], folder="tools", prompt="Take the newer types.", model="fake-1")
        box = _box("Take the newer types.")
        await app.wait_until(f"!!{box}")
        new = await _launch(app, box)
        title = 'Upgrade @types/node to "v22" <b>'
        await app.eval(f"window.__bridge.actions.ws.call('rename', {json.dumps({'session': new, 'title': title})}).then(() => true)")
        there.close(task)
        await _look(app)
        await _says(app, box, "Finished ")
        await _press(app, box, "Have it checked")
        pane = f"document.querySelector('.pane[data-session={json.dumps(chat)}]')"
        await app.wait_until(f"[...{pane}.querySelectorAll('.msg-report summary')].at(-1)?.textContent === {json.dumps('Report from ' + title)}")
        await app.wait_until(f"[...{pane}.querySelectorAll('.msg-assistant')].at(-1)?.textContent.includes('The operator asks you to check it.')")  # what comes after it shows

    run(scenario())


def test_a_part_of_a_chat_that_cannot_be_drawn(app, run, there, folders) -> None:
    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        await app.eval(
            f"(() => {{ window.__error = console.error; window.__said = 0; console.error = () => {{ window.__said += 1; }}; const log = window.__bridge.store.logs.get({json.dumps(chat)}); "
            "log.records.push({ seq: 1e6, ts: 1, kind: 'chat_offer', data: null }, { seq: 1e6 + 1, ts: 2, kind: 'text', data: { text: 'What comes after it.', message_id: 'z' } }); log.version += 1; "
            f"window.__bridge.actions.openSessionInFocusedPane({json.dumps(chat)}); return true; }})()"
        )
        try:
            await _tool(app, chat, "look_at_tasks")  # so that it is drawn again
            pane = f"document.querySelector('.pane[data-session={json.dumps(chat)}]')"
            text = await app.wait_until(f"{pane}.textContent.includes('What comes after it.') && {pane}.textContent")
            assert "Bridge could not show this part of the chat." in text and await app.eval("window.__said") == 1
        finally:
            await app.eval("(() => { console.error = window.__error; return true; })()")
            await app.eval(f"(() => {{ const log = window.__bridge.store.logs.get({json.dumps(chat)}); log.records = log.records.filter((r) => r.seq < 1e6); log.version += 1; return true; }})()")

    run(scenario())


def test_sent_from_the_message_box(app, run, there, folders) -> None:
    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        (task,) = await _tasks(app, there, "To be sent later")
        await _tool(app, chat, "offer_chat", tasks=[task], folder="tools", prompt="Wait for my word.", model="fake-1")
        box = _box("Wait for my word.")
        await app.wait_until(f"!!{box}")
        new = await _launch(app, box, send=False)
        waits = "Its prompt has not been sent. It waits in the message box of that chat."
        await app.wait_until(f"{box}.querySelector('.offer-note').textContent === {json.dumps(waits)}")
        area = f".pane[data-session={json.dumps(new)}] .composer-textarea"
        await app.wait_until(f"document.querySelector({json.dumps(area)}).value.endsWith('Wait for my word.')")
        await app.click(area)
        await app.press("Enter")
        await app.wait_until(f"document.querySelector('.pane[data-session={json.dumps(new)}]').innerText.includes('echo: Take Vikunja task')")
        await app.wait_until(f"{box}.querySelector('.offer-note').hidden && {box}.dataset.state === 'started'")

        # The task is still open, and the triage offers the next prompt for it: that one has the button in the Backlog.
        await _tool(app, chat, "offer_chat", tasks=[task], folder="tools", prompt="Go on with it.", model="fake-2", effort="high")
        await _open_backlog(app)
        await app.wait_until(f"{_row('To be sent later')}?.querySelector('.backlog-offer-btn')?.textContent === '▶ fake-2, high'")

    run(scenario())


def test_what_the_sheet_of_an_offer_does(app, run, there, folders) -> None:
    value = "document.querySelector('#handoff-modal [data-option=%s]').value"
    warning = "(() => { const w = document.querySelector('.handoff-offer-warning'); return w.hidden ? '' : w.textContent; })()"

    async def _choose(control: str, wanted: str) -> None:
        await app.eval(f"(() => {{ const s = document.querySelector('#handoff-modal {control}'); s.value = {json.dumps(wanted)}; s.dispatchEvent(new Event('change', {{ bubbles: true }})); return true; }})()")

    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        one, two = await _tasks(app, there, "First half", "Second half")
        await _tool(app, chat, "offer_chat", tasks=[one, two], folder="tools", prompt="Do both halves.", model="fake-2", effort="high")
        box = _box("Do both halves.")
        await app.wait_until(f"!!{box}")
        there.close(one)
        await _look(app)
        await app.wait_until(f"{_item('First half')}.status === 'done'")

        await _open_sheet(app, box)
        assert await app.text(".handoff-offer-since") == f"{one} is closed by now."
        # An agent that only reads does not run in Auto, and what was offered stays.
        await _choose("[data-control=handoff-blueprint]", "builtin:code-reviewer")
        assert [await app.eval(value % name) for name in ("mode", "model", "effort")] == ["plan", "fake-2", "high"]
        await _choose("[data-control=handoff-blueprint]", "")
        assert [await app.eval(value % name) for name in ("mode", "model", "effort")] == ["auto", "fake-2", "high"]
        # Whoever holds Enter a little too long on the button that opens the sheet has not started anything.
        await app.eval("(() => { const b = document.querySelector('.handoff-btn-send'); b.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', repeat: true, bubbles: true, cancelable: true })); return true; })()")
        await asyncio.sleep(0.2)
        assert not await app.eval("document.querySelector('#handoff-modal').hidden") and await app.eval(f"{box}.dataset.state") == "open"
        await app.press("Escape")

        # The model is gone meanwhile. That stays said until another one is chosen.
        kept = await app.eval("(() => { const o = window.__bridge.store.harnesses.fake.options.find((x) => x.name === 'model'); window.__kept = o.choices; o.choices = o.choices.filter((c) => c.value !== 'fake-2'); return o.choices.length; })()")
        try:
            await _press(app, box, "Launch fresh session…")
            await app.wait_until("!document.querySelector('#handoff-modal').hidden")
            said = "fake-2 is not offered by Fake adapter here any more. Choose another one."
            assert kept and await app.eval(warning) == said
            await _choose("[data-option=mode]", "plan")
            assert await app.eval(warning) == said
            await _choose("[data-option=model]", "fake-1")
            assert await app.eval(warning) == ""
        finally:
            await app.eval("(() => { window.__bridge.store.harnesses.fake.options.find((x) => x.name === 'model').choices = window.__kept; return true; })()")
            await app.press("Escape")
        await app.wait_until("document.querySelector('#handoff-modal').hidden")

    run(scenario())


def test_what_it_writes_is_text(app, run, there, folders) -> None:
    async def scenario() -> None:
        chat = await _triage(app, folders["tools"])
        (task,) = await _tasks(app, there, "Whatever it says")
        short = HOSTILE[:300]
        await _tool(app, chat, "offer_chat", tasks=[task], folder="tools", prompt=f"{HOSTILE}\n\n```\n{LONG}\n```", model="fake-1", why=short, after=short, checked=short)
        box = _box("window.__offerhit")
        await app.wait_until(f"!!{box}")
        assert await app.eval(f"[window.__offerhit ?? null, {box}.querySelectorAll('img, script').length, {box}.querySelectorAll('.offer-about b').length]") == [None, 0, 0]
        pane = f"document.querySelector('.pane[data-session={json.dumps(chat)}]')"
        assert await app.eval(f"(() => {{ const p = {pane}.getBoundingClientRect(), b = {box}.getBoundingClientRect(); return [b.left >= p.left, b.right <= p.right, document.documentElement.scrollWidth <= innerWidth]; }})()") == [True, True, True]
        await _open_sheet(app, box)
        assert await app.eval("(() => { const m = document.querySelector('#handoff-modal .modal').getBoundingClientRect(); return [window.__offerhit ?? null, m.left >= 0 && m.right <= innerWidth]; })()") == [None, True]
        await app.press("Escape")
        await app.wait_until("document.querySelector('#handoff-modal').hidden")

    run(scenario())
