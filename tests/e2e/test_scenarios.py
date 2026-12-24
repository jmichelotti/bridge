"""End-to-end scenarios in the real Bridge window (ON-025, spec section 4).

One fake, off-screen sandbox serves the module (the ``app`` fixture). Each
test starts its own session in a fresh pane; afterwards ``fresh_pane``
closes the test's panes, resets the layout to one pane and checks that the
page logged no new error. Assertions read page text, wire records and
geometry only.
"""

from __future__ import annotations

import asyncio
import json
import time

import aiohttp
import pytest

from bridge.testkit import SandboxError
from tests.e2e.conftest import _reset_layout

pytestmark = pytest.mark.e2e

# Read from bridge/gui/js: composer.js (statusline, textarea, the Send /
# Interrupt button in .composer-input-row), header.js (draft harness select,
# working/stopped/failed pills, .pane-stop-btn, "Split pane"), sessions.js
# (sidebar state badge, folder toggle), cards.js (request cards, question
# options, "Send answer"), chat.js ("Turn interrupted." / "Turn failed."),
# panes.js (the pane's data-session, .composer-wrap, the resume bar).
SIDEBAR = "#sidebar"
COMPOSER = ".pane.focused .composer-textarea"
HARNESS_PICKER = '.pane.focused select[data-control="draft-harness"]'
STATUSLINE = ".pane.focused .composer-statusline"


def _pane(sid: str) -> str:
    return f".pane[data-session={json.dumps(sid)}]"


def _card(sid: str, request: dict) -> str:
    return f'{_pane(sid)} .req-card[data-request-id={json.dumps(request["request_id"])}]'


def _badge(sid: str) -> str:
    return f"#session-list .session-row[data-session={json.dumps(sid)}] .state-badge"


async def _wait_chat(app, sid: str, text: str, *, timeout: float = 10.0) -> None:
    chat = json.dumps(f"{_pane(sid)} .chat-scroll")
    await app.wait_until(
        f"(() => {{ const c = document.querySelector({chat}); "
        f"return !!c && c.innerText.includes({json.dumps(text)}); }})()",
        timeout=timeout,
    )


def _state(sid: str) -> str:
    return f"(window.__bridge.store.sessions.get({json.dumps(sid)}) || {{}}).state"


async def _wait_pane(app, sid: str, pill: str, text: str, *, timeout: float = 10.0) -> None:
    """Wait until the session's pane shows ``pill`` and ``text`` (its resume bar)."""
    pane = json.dumps(_pane(sid))
    await app.wait_until(
        f"(() => {{ const p = document.querySelector({pane}); "
        f"return !!p && !!p.querySelector({json.dumps(pill)}) "
        f"&& p.innerText.includes({json.dumps(text)}); }})()",
        timeout=timeout,
    )


def _positive(box: dict | None) -> bool:
    return bool(box) and box["width"] > 0 and box["height"] > 0


def test_boot_has_no_errors_and_core_ui(app, run):
    async def scenario():
        assert app.errors() == []
        for selector in (SIDEBAR, COMPOSER, HARNESS_PICKER, STATUSLINE):
            assert _positive(await app.box(selector)), selector

    run(scenario())


def test_streaming_turn(app, run):
    async def scenario():
        sid, tid = await app.send("long", folder=app.paths.work)
        chat = json.dumps(f"{_pane(sid)} .chat-scroll")
        read = (
            f"(() => {{ const c = document.querySelector({chat}); "
            "return c ? c.innerText : ''; })()"
        )
        # The reply must show while it streams: a chunk, but not the last
        # (the fake sends 40 chunks over about 2.6 s).
        seen = False
        deadline = time.monotonic() + 5.0
        while not seen and time.monotonic() < deadline:
            text = await app.eval(read) or ""
            assert "chunk 40" not in text, "no partial reply was seen before the end"
            seen = "chunk 1 " in text
            if not seen:
                await asyncio.sleep(0.05)
        assert seen, "the streaming reply never showed"

        assert await app.wait_turn_done(tid) == "normal"
        records = [r for r in await app.records(sid) if r.get("turn_id") == tid]
        done = next(r["seq"] for r in records if r["kind"] == "turn_done")
        texts = [r for r in records if r["kind"] == "text" and r["seq"] < done]
        assert len(texts) >= 2

        await _wait_chat(app, sid, "chunk 40")
        # The fake's usage reports $0.0005 for the turn.
        statusline = f"{_pane(sid)} .composer-statusline"
        await app.wait_until(
            f"document.querySelector({json.dumps(statusline)}).innerText"
            ".includes('session: $0.0005')"
        )

    run(scenario())


def test_plan_limits_statusline_segments(app, run):
    """ON-032, ON-034: the Claude and Codex limits show, and the statusline stays in its pane."""

    async def scenario():
        codex, claude = "codex: 5h 11% used · 7d 15% used · ~$38.30", "claude: 5h 11% used · 7d 15% used · $205.37"
        # The page fetches the real numbers a moment after a turn, so these are set again until they show.
        await app.wait_until(
            """(async () => {
              const { setUsageSummary } = await import(new URL("js/store.js", document.baseURI).href);
              const windows = [
                { label: "5h", minutes: 300, used_percent: 11, resets_at: 4102444800 },
                { label: "7d", minutes: 10080, used_percent: 15, resets_at: 4102444800 },
              ];
              setUsageSummary({
                today: {}, month: {},
                month_by_harness: {
                  claude: {
                    dollars: 205.37, unknown_turns: 0, turns: 128,
                    limits: { source: "live", as_of: 0, windows },
                  },
                  opencode: { quota_dollars: 0.42, unknown_turns: 0, turns: 3 },
                  codex: {
                    quota_dollars: 38.3, unknown_turns: 0, turns: 26,
                    limits: { source: "live", as_of: 0, windows },
                  },
                },
              });
              const says = document.querySelector(STATUSLINE).innerText;
              return says.includes(CODEX) && says.includes(CLAUDE);
            })()""".replace("STATUSLINE", json.dumps(STATUSLINE)).replace("CODEX", json.dumps(codex)).replace("CLAUDE", json.dumps(claude))
        )
        line, pane = await app.box(STATUSLINE), await app.box(".pane.focused")
        assert line["x"] >= pane["x"]
        assert line["x"] + line["width"] <= pane["x"] + pane["width"] + 1

    run(scenario())


def test_reduced_motion_keeps_working_spinners_calm(app, run):
    """With Windows animation effects off, every working spinner must keep
    turning at a calm pace: not race (ON-027), not freeze (ON-029, ON-030)."""

    async def scenario():
        await app.cdp.call(
            "Emulation.setEmulatedMedia",
            {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]},
        )
        try:
            sid, tid = await app.send("long", folder=app.paths.work)
            icon = f"#session-list .session-row[data-session={json.dumps(sid)}] .state-icon"
            found = await app.wait_until(
                f"(() => {{ const i = document.querySelector({json.dumps(icon)}); "
                "if (!i || i.closest('.session-row').dataset.state !== 'working') return null; "
                "const racing = document.getAnimations()"
                ".filter(a => a.effect.getTiming().iterations === Infinity"
                " && a.effect.getTiming().duration < 100)"
                ".map(a => a.effect.target.className + ' ' + a.animationName); "
                "const read = e => { const s = getComputedStyle(e); "
                "return [s.animationName, s.animationDuration, s.animationIterationCount]; }; "
                "const probe = (html, sel) => { const e = document.createElement('div'); "
                "e.innerHTML = html; document.body.append(e); "
                "const r = read(e.querySelector(sel)); e.remove(); return r; }; "
                "return { row: read(i), "
                "folder: probe('<i class=folder-rollup-working></i>', 'i'), "
                "reopen: probe('<i class=sidebar-reopen-working></i>', 'i'), "
                "zoom: probe('<b class=ws-zoom-tab data-state=working>"
                "<i class=ws-zoom-dot></i></b>', 'i'), "
                "avatar: probe('<b class=\"bp-avatar is-active\">"
                "<i class=bp-avatar-ring></i></b>', 'i'), "
                "racing }; })()",
                timeout=5.0,
            )
            calm = ["spin", "1.2s", "infinite"]
            assert found == {
                "row": calm,
                "folder": calm,
                "reopen": calm,
                "zoom": calm,
                "avatar": ["bp-orbit-spin", "1.35s", "infinite"],
                "racing": [],
            }

            # They really turn on screen, including while the reply streams in.
            live = [icon, ".pane.focused .chat-activity-spinner",
                    ".pane.focused .pane-working-spinner"]
            await app.wait_until(
                f"{json.dumps(live)}.every(s => document.querySelector(s))", timeout=5.0
            )
            samples = []
            for _ in range(6):
                samples.append(
                    await app.eval(
                        f"{json.dumps(live)}.map(s => "
                        "getComputedStyle(document.querySelector(s)).transform)"
                    )
                )
                await asyncio.sleep(0.1)
            for selector, angles in zip(live, zip(*samples)):
                assert len(set(angles)) >= 4, (selector, angles)
            assert await app.wait_turn_done(tid) == "normal"
        finally:
            await app.cdp.call("Emulation.setEmulatedMedia", {"features": []})

    run(scenario())


# Adds finished records straight to the page's store, as if they had been
# replayed. They carry no seq, so the session's real records still count.
_SEED = """import("/js/store.js").then(m => {
  const sid = %s, md = "Some **bold** text and `code`.\\n\\n- one\\n- two\\n\\n```py\\nx = 1\\n```\\n";
  for (let i = 0; i < %d; i++) {
    m.applyRecord(sid, { kind: "text", data: { text: md.repeat(1 + i %% 4), message_id: "seed" + i } });
    m.applyRecord(sid, { kind: "tool_started", data: { tool_id: "seed-t" + i, name: "Read", title: "Read a.py", shape: "read", input: {} } });
    m.applyRecord(sid, { kind: "tool_updated", data: { tool_id: "seed-t" + i, status: "done", output: "ok" } });
  }
  return true;
})"""


def test_long_chat_skips_offscreen_layout_and_keeps_scroll(app, run):
    """Messages out of view are not laid out (ON-035), and neither following
    the reply nor reading further up jumps because of it."""

    async def scenario():
        sid, tid = await app.send("hello", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        assert await app.eval(_SEED % (json.dumps(sid), 150)) is True
        chat = f"document.querySelector({json.dumps(_pane(sid) + ' .chat-scroll')})"
        gap = f"(c => c.scrollHeight - c.scrollTop - c.clientHeight)({chat})"
        await app.wait_until(f"{chat}.children.length > 300", timeout=5.0)
        # Records settle about a second after they last changed.
        await app.wait_until(
            f"[...{chat}.children].filter(e => e.firstElementChild && "
            "!e.firstElementChild.checkVisibility({ contentVisibilityAuto: true })).length > 250",
            timeout=5.0,
        )
        assert await app.eval(gap) <= 2
        # Read further up: what is on screen stays put while a reply streams.
        await app.eval(f"{chat}.scrollTop = {chat}.scrollHeight * 0.4, true")
        await asyncio.sleep(0.5)
        top = (
            f"(c => {{ const r = c.getBoundingClientRect(); window.__anchor ||= "
            "[...c.children].find(e => e.getBoundingClientRect().top > r.top + 50); "
            f"return window.__anchor.getBoundingClientRect().top; }})({chat})"
        )
        before = await app.eval(f"delete window.__anchor, {top}")
        sid2, tid = await app.send("long")
        assert sid2 == sid
        moved = []
        for _ in range(8):
            await asyncio.sleep(0.2)
            moved.append(abs(await app.eval(top) - before))
        assert max(moved) <= 2, moved

        # Back at the bottom, the view follows the reply again.
        await app.eval(f"{chat}.scrollTop = {chat}.scrollHeight, true")
        assert await app.wait_turn_done(tid) == "normal"
        await _wait_chat(app, sid, "chunk 40")
        await asyncio.sleep(0.3)
        assert await app.eval(gap) <= 2

        # Text in skipped records can still be selected, copied and found.
        copied = await app.eval(
            f"getSelection().selectAllChildren({chat}), new Promise(r => "
            "requestAnimationFrame(() => requestAnimationFrame(() => r(getSelection().toString()))))"
        )
        assert "echo: hello" in copied and "chunk 40" in copied
        found = await app.eval(
            "getSelection().removeAllRanges(), window.find('echo: hello', false, true) && "
            f"{chat}.contains(getSelection().anchorNode)"
        )
        await app.eval("getSelection().removeAllRanges(), true")
        assert found is True

    run(scenario())


def test_streaming_redraws_are_paced(app, run):
    """A streamed reply is redrawn about 5 times a second, not once per chunk (ON-035)."""

    async def scenario():
        await app.eval(
            "window.__redraws = 0, window.__watch = new MutationObserver(ms => { "
            "if (ms.some(m => m.target.className === 'msg-assistant-content')) window.__redraws++; }), "
            "window.__watch.observe(document.body, { childList: true, subtree: true }), true"
        )
        try:
            started = time.monotonic()
            sid, tid = await app.send("long", folder=app.paths.work)
            assert await app.wait_turn_done(tid) == "normal"
            await _wait_chat(app, sid, "chunk 40")
            took = time.monotonic() - started
            redraws = await app.eval("window.__redraws")
        finally:
            await app.eval("window.__watch.disconnect(), true")
        assert 4 <= redraws <= took * 5 + 3, (redraws, took)

    run(scenario())


def test_fast_turn(app, run):
    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        await _wait_chat(app, sid, "echo: hi")
        # Within 2 s of the end the session shows done, not working.
        badge = json.dumps(_badge(sid))
        pill = json.dumps(f"{_pane(sid)} .pane-working-pill")
        await app.wait_until(
            f"(() => {{ const b = document.querySelector({badge}); "
            f"return !!b && /^done/i.test(b.innerText) "
            f"&& !document.querySelector({pill}); }})()",
            timeout=2.0,
        )

    run(scenario())


def test_permission_allow_and_deny(app, run):
    async def scenario():
        sid, first = await app.send("perm", folder=app.paths.work)
        request = await app.wait_request(first)
        await app.click_text("Allow", within=_card(sid, request))
        assert await app.wait_turn_done(first) == "normal"
        # The reply is markdown: the command renders as code, without backticks.
        await _wait_chat(app, sid, "Ran git push origin main successfully.")

        same, second = await app.send("perm")
        assert same == sid
        request2 = await app.wait_request(second)
        await app.click_text("Deny", within=_card(sid, request2))
        assert await app.wait_turn_done(second) == "normal"
        await _wait_chat(app, sid, "Denied git push origin main.")

        # Both cards are closed and none is left open.
        open_card = json.dumps(f"{_pane(sid)} .req-card:not(.resolved)")
        await app.wait_until(f"!document.querySelector({open_card})")
        for req in (request, request2):
            assert await app.exists(_card(sid, req) + ".resolved")

    run(scenario())


def test_question_answer(app, run):
    async def scenario():
        sid, tid = await app.send("question", folder=app.paths.work)
        request = await app.wait_request(tid)
        card = _card(sid, request)
        # The fake offers "main" first and "fix/branch" second; pick the second.
        await app.click_text("fix/branch", within=card)
        await app.click_text("Send answer", within=card)
        assert await app.wait_turn_done(tid) == "normal"
        # The card also lists the options, so match the reply itself.
        await _wait_chat(
            app, sid,
            "Received answers: {'Which branch should receive the change?': 'fix/branch'}",
        )
        await app.wait_until(f"!!document.querySelector({json.dumps(card + '.resolved')})")

    run(scenario())


def test_interrupt_stop_and_crash(app, run):
    async def scenario():
        # Interrupt a streaming turn from the composer's Interrupt button.
        sid, tid = await app.send("long", folder=app.paths.work)
        await _wait_chat(app, sid, "chunk 1 ")
        await app.click_text("Interrupt", within=f"{_pane(sid)} .composer-input-row")
        assert await app.wait_turn_done(tid) == "interrupted"
        await _wait_chat(app, sid, "Turn interrupted.")
        records = [r for r in await app.records(sid) if r.get("turn_id") == tid]
        assert not any(r["kind"] == "text" and "chunk 40" in r["data"].get("text", "")
                       for r in records), "the turn ran to the end"

        # Stop the now idle session from the pane header.
        await app.wait_until(f"{_state(sid)} === 'idle'")
        await app.click(f"{_pane(sid)} .pane-stop-btn")
        await _wait_pane(app, sid, ".pane-stopped-pill", "This session is stopped.")
        assert await app.eval(_state(sid)) == "stopped"
        textarea = json.dumps(f"{_pane(sid)} .composer-textarea")
        assert await app.eval(f"document.querySelector({textarea}).disabled") is True

        # A harness that dies mid-turn: the error shows and the session fails.
        crashed, turn = await app.send("crash", folder=app.paths.work)
        assert crashed != sid
        assert await app.wait_turn_done(turn) == "failed"
        await _wait_chat(app, crashed, "Fake harness process exited unexpectedly")
        await _wait_chat(app, crashed, "Turn failed.")
        # A collapsed folder hides failed sessions from the sidebar, so the
        # pane's own pill and resume bar carry the failed state.
        await _wait_pane(app, crashed, ".pane-failed-pill", "This session failed.")
        assert await app.eval(_state(crashed)) == "failed"

    run(scenario())


# Every pane in the main area, its composer box, input row and textarea:
# rectangles, and whether the textarea is the hit target at its centre.
_LAYOUT = """(() => {
  const box = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { left: r.left, top: r.top, right: r.right, bottom: r.bottom,
             width: r.width, height: r.height };
  };
  const panes = Array.from(document.querySelectorAll("#main-area .pane")).map((p) => {
    const ta = p.querySelector(".composer-textarea");
    let hit = false;
    if (ta) {
      const r = ta.getBoundingClientRect();
      const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      hit = !!h && (h === ta || ta.contains(h));
    }
    return {
      index: p.dataset.paneIndex,
      pane: box(p),
      composer: box(p.querySelector(".composer-wrap")),
      row: box(p.querySelector(".composer-input-row")),
      textarea: box(ta),
      hit,
    };
  });
  return {
    width: window.innerWidth, height: window.innerHeight,
    sidebar: box(document.getElementById("sidebar")),
    main: box(document.getElementById("main-area")),
    panes,
  };
})()"""


def _inside(inner: dict, outer: dict, slack: float = 1.0) -> bool:
    return (
        inner["left"] >= outer["left"] - slack
        and inner["top"] >= outer["top"] - slack
        and inner["right"] <= outer["right"] + slack
        and inner["bottom"] <= outer["bottom"] + slack
    )


def _check_layout(layout: dict, count: int) -> None:
    viewport = {"left": 0, "top": 0, "right": layout["width"], "bottom": layout["height"]}
    panes = layout["panes"]
    assert len(panes) == count, f"{len(panes)} panes shown, not {count}"
    for p in panes:
        where = f"pane {p['index']} of {count}"
        for part in ("pane", "composer", "row", "textarea"):
            rect = p[part]
            assert rect is not None, f"{where}: no {part}"
            assert rect["width"] > 200 and rect["height"] > 0, f"{where}: {part} size {rect}"
            assert _inside(rect, viewport), f"{where}: {part} {rect} outside the viewport"
            if part != "pane":
                assert _inside(rect, p["pane"]), f"{where}: {part} {rect} outside its pane"
        assert p["hit"], f"{where}: the composer textarea is not the hit target at its centre"
    side, main = layout["sidebar"], layout["main"]
    overlap = (
        side["left"] < main["right"] and main["left"] < side["right"]
        and side["top"] < main["bottom"] and main["top"] < side["bottom"]
    )
    assert not overlap, f"the sidebar {side} intersects the main area {main}"


def test_layout_geometry_one_two_three_panes(app, run):
    async def scenario():
        # The size bridge/app.py gives its window. A session without a screen (Remote Desktop disconnected) allows only 1024x600.
        await app.cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1360, "height": 860, "deviceScaleFactor": 1, "mobile": False})
        try:
            sid, tid = await app.send("hi", folder=app.paths.work)
            assert await app.wait_turn_done(tid) == "normal"
            for count in (1, 2, 3):
                if count > 1:
                    await app.click('.pane.focused .pane-win-btn[title="Split pane"]')
                await app.wait_until(
                    f"document.querySelectorAll('#main-area .pane').length === {count}"
                )
                _check_layout(await app.eval(_LAYOUT), count)
        finally:
            await app.cdp.call("Emulation.clearDeviceMetricsOverride", {})

    run(scenario())


# Last in the module: it restarts the shared window.
async def _reload_page(app) -> None:
    """What the window does after its engine died: load the page anew from the same Bridge."""
    await app.eval("window.__old = true")
    await app.cdp.call("Page.reload", {"ignoreCache": True})
    for _ in range(100):
        await asyncio.sleep(0.1)
        try:
            if await app.eval("!window.__old && !!(window.__bridge && window.__bridge.boot && window.__bridge.boot.ok)"):
                return
        except SandboxError:
            continue  # between two documents
    raise AssertionError("the page did not come back")


def test_unsent_text_survives_a_reload_and_another_chat(app, run):
    """A window that lost its engine loads the page anew: what was typed must still be there (ON-040)."""

    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        other, tid = await app.send("ho", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        box = f"{_pane(sid)} .composer-textarea"
        value = f"(document.querySelector({json.dumps(box)}) || {{}}).value"
        half = "half a thought\nand a second line\nand a third"

        await app.fill(box, half)
        await app.wait_until(f"window.__bridge.unsent({json.dumps(sid)}) === {json.dumps(half)}")
        await asyncio.sleep(0.6)  # it is told to Bridge in short pauses, not at every key
        await _reload_page(app)
        await app.wait_until(f"{value} === {json.dumps(half)}")
        # All of it can be read, not only its first line.
        await app.wait_until(f"document.querySelector({json.dumps(box)}).offsetHeight > 40")

        # Another chat in the same pane, and back: until now that lost it too.
        index = await app.eval(f"Number(document.querySelector({json.dumps(_pane(sid))}).dataset.paneIndex)")
        show = "(sid) => { window.__bridge.actions.assignSessionToPane(%d, sid); }" % index
        await app.eval(f"({show})(null)")
        await app.wait_until(f"!document.querySelector({json.dumps(_pane(sid))})")
        await app.eval(f"({show})({json.dumps(sid)})")
        await app.wait_until(f"{value} === {json.dumps(half)}")

        # Once sent it is gone, also after another reload.
        await app.eval(f"document.querySelector({json.dumps(box)}).focus()")
        await app.press("Enter")
        await _wait_chat(app, sid, "echo: half a thought")
        assert await app.eval(value) == ""
        await asyncio.sleep(0.6)
        await _reload_page(app)
        await app.wait_until(f"!!document.querySelector({json.dumps(box)})")
        await asyncio.sleep(0.3)
        assert await app.eval(value) == ""

    run(scenario())


_BOXES = """(() => window.__bridge.store.panes.map((p, i) => {
  const box = document.querySelector('.pane[data-pane-index="' + i + '"] .composer-textarea');
  return box ? box.value : null;
}))()"""


async def _boxes(app, *expected: str) -> None:
    """Wait until the message boxes, pane by pane, hold these texts."""
    try:
        await app.wait_until(f"JSON.stringify({_BOXES}) === {json.dumps(json.dumps(list(expected), separators=(',', ':')))}")
    except SandboxError:
        assert await app.eval(_BOXES) == list(expected)


async def _type_in(app, index: int, text: str) -> None:
    await app.wait_until(f"(document.querySelector({json.dumps(_box(index))}) || {{ disabled: true }}).disabled === false")
    await app.fill(_box(index), text)


def _box(index: int) -> str:
    return f'.pane[data-pane-index="{index}"] .composer-textarea'


_DO = "window.__bridge.actions"


def test_unsent_text_for_new_chats(app, run):
    """The box of a chat that does not exist yet keeps its text too, wherever its pane goes, until it is
    sent or its pane is closed (ON-040)."""

    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        await _reset_layout(app)
        await app.eval(f"{_DO}.splitPane()")
        await app.wait_until("document.querySelectorAll('.pane .composer-textarea').length === 2")
        await _type_in(app, 0, "text A")
        await _type_in(app, 1, "text B")
        await asyncio.sleep(0.6)
        await _reload_page(app)
        await _boxes(app, "text A", "text B")

        # "Main" swaps the two, and each text stays in its box, also after a reload.
        await app.eval("import('./js/store.js').then((store) => store.promotePaneToMain(1))")
        await _boxes(app, "text B", "text A")
        await asyncio.sleep(0.6)
        await _reload_page(app)
        await _boxes(app, "text B", "text A")

        # Looking something up in another chat, in the same pane, and back.
        await app.eval(f"{_DO}.assignSessionToPane(1, {json.dumps(sid)})")
        await _boxes(app, "text B", "")
        await app.eval(f"{_DO}.assignSessionToPane(1, null)")
        await _boxes(app, "text B", "text A")

        # Closing a box throws its text away. Closing a pane that shows a chat does not touch the text
        # that is waiting under it: the next empty box has it.
        await app.eval(f"{_DO}.assignSessionToPane(1, {json.dumps(sid)})")
        await _boxes(app, "text B", "")
        await app.eval(f"{_DO}.closePane(1)")
        await _boxes(app, "text B")
        await app.eval(f"{_DO}.splitPane()")
        await _boxes(app, "text B", "text A")
        await app.eval(f"{_DO}.closePane(1)")
        await _boxes(app, "text B")
        await app.eval(f"{_DO}.splitPane()")
        await _boxes(app, "text B", "")
        await app.eval(f"{_DO}.closePane(0)")
        await _boxes(app, "")

    run(scenario())


def test_a_chat_in_two_panes_has_one_unsent_text(app, run):
    """What is sent from one of them must not stay in the other, ready to be sent again (ON-040)."""

    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        await _reset_layout(app)
        await app.eval(f"{_DO}.assignSessionToPane(0, {json.dumps(sid)})")
        await app.wait_until(f"!!document.querySelector({json.dumps(_pane(sid))})")
        await _type_in(app, 0, "only once")
        await app.eval(f"{_DO}.openSessionInNewPane({json.dumps(sid)})")
        await _boxes(app, "only once", "only once")
        await _type_in(app, 1, "only once, please")
        await _boxes(app, "only once, please", "only once, please")
        await app.eval(f"document.querySelector({json.dumps(_box(1))}).focus()")
        await app.press("Enter")
        await _wait_chat(app, sid, "echo: only once, please")
        await _boxes(app, "", "")

        # Another page counts too: the crash page and the waiting panel offer Bridge in an outside browser.
        await asyncio.sleep(0.6)  # what was changed here a moment ago wins over what comes from there
        address = (await app.eval("location.href")).replace("http", "ws", 1).replace("/?", "/ws?")
        async with aiohttp.ClientSession() as http, http.ws_connect(address) as browser:
            await browser.send_json({"id": "1", "op": "keep_unsent", "key": sid, "text": "from a browser"})
            await _boxes(app, "from a browser", "from a browser")
            await browser.send_json({"id": "2", "op": "keep_unsent", "key": sid, "text": ""})
            await _boxes(app, "", "")

    run(scenario())


def test_a_first_message_that_cannot_go_out_waits_in_its_chat(app, run):
    """The chat is made, and then its message is refused: until now the text was gone (ON-040)."""

    async def scenario():
        await app.eval(
            f"(() => {{ const ws = {_DO}.ws, call = ws.call; ws.call = (op, ...rest) => {{ "
            "if (op !== 'send') return call.call(ws, op, ...rest); "
            "ws.call = call; return Promise.reject(new Error('refused for the test')); }; })()"
        )
        await _type_in(app, 0, "a long first message")
        await app.eval(f"document.querySelector({json.dumps(_box(0))}).focus()")
        folder = json.dumps(str(app.paths.work))
        await app.eval(f"(() => {{ const p = window.__bridge.store.panes[0]; p.draft.folder = {folder}; p.draft.harness = 'fake'; }})()")
        await app.press("Enter")
        await app.wait_until("!!window.__bridge.store.panes[0].session")
        await _boxes(app, "a long first message")
        sid = await app.eval("window.__bridge.store.panes[0].session")
        assert not [r for r in await app.records(sid) if r["kind"] == "user_message"]
        await app.press("Enter")
        await _wait_chat(app, sid, "echo: a long first message")
        await _boxes(app, "")

    run(scenario())


def test_restart_shows_history(app, run):
    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        await _wait_chat(app, sid, "echo: hi")
        await app.fill(f"{_pane(sid)} .composer-textarea", "not sent yet")
        panes = await app.eval("window.__bridge.store.panes.length")
        for n, text in enumerate(("a new one", "and another")):
            await app.eval(f"{_DO}.splitPane()")
            await _type_in(app, panes + n, text)
        await asyncio.sleep(0.6)

        await app.restart()
        # The panes are not kept over a launch, but every text for a new chat gets a box again (ON-040).
        await _boxes(app, "a new one", "and another")

        # Folders start collapsed with stopped sessions hidden (ON-023), and
        # the pane layout does not survive a launch: show the folder's
        # sessions, then open this one from its row. The sidebar re-renders
        # as the new process reports in, which can swallow a click (pressed
        # on the old element, released on its replacement), so each step is
        # tried up to three times.
        row = f"#session-list .session-row[data-session={json.dumps(sid)}]"
        opened = f"!!document.querySelector({json.dumps(_pane(sid))})"
        for _ in range(3):
            if not await app.exists(row):
                await app.click('#session-list .folder-toggle-btn[aria-expanded="false"]')
            try:
                await app.wait_until(f"!!document.querySelector({json.dumps(row)})", timeout=2.0)
                await app.click(row)
                await app.wait_until(opened, timeout=2.0)
                break
            except SandboxError:
                continue
        await _wait_chat(app, sid, "echo: hi")
        typed = f"document.querySelector({json.dumps(_pane(sid) + ' .composer-textarea')}).value"
        await app.wait_until(f"{typed} === 'not sent yet'")  # ON-040

    run(scenario())


def test_background_badge(app, run):
    """ON-039: a chat whose turn is over but whose command still runs is waiting, not done."""

    async def scenario():
        sid, tid = await app.send("background", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        await _open_folder(app, sid)
        await _says(app, _badge(sid), "Waiting for a command")
        await _wait_chat(app, sid, "It runs in the background.")
        _, tid = await app.send("background done")
        assert await app.wait_turn_done(tid) == "normal"
        await _says(app, _badge(sid), "Done")

    run(scenario())


# ---- helpers (ON-039): helpers.js (the card in the chat), cards.js (Bridge's own card), sessions.js (rows under the lead) ----


def _helper_card(sid: str, nth: int = 0) -> str:
    return f"{_pane(sid)} .helper-card[data-index={json.dumps(str(nth))}]"


async def _helper_of(app, sid: str) -> str:
    """The newest helper of a chat."""
    found = (
        "(() => { const all = Array.from(window.__bridge.store.sessions.values())"
        f".filter((s) => s.helper && s.helper.lead === {json.dumps(sid)});"
        " all.sort((a, b) => (b.created_at || 0) - (a.created_at || 0)); return all.length ? all[0].session_id : null; })()"
    )
    return await app.wait_until(found)


async def _says(app, selector: str, *texts: str, timeout: float = 10.0) -> None:
    """Wait until the element shows every text. Letter case does not count: badges are capitals by style."""
    await app.wait_until(
        f"(() => {{ const e = document.querySelector({json.dumps(selector)}); const says = e ? e.innerText.toLowerCase() : ''; "
        f"return {json.dumps([t.lower() for t in texts])}.every((t) => says.includes(t)); }})()",
        timeout=timeout,
    )


async def _unseen(app, selector: str) -> None:
    """Wait until nothing that matches is on the page to be seen."""
    await app.wait_until(f"!Array.from(document.querySelectorAll({json.dumps(selector)})).some((e) => e.offsetParent)")


async def _at_rest(app, sid: str) -> None:
    """The page shows the end of the turn, so the chat does not scroll away under a click any more."""
    await _open_folder(app, sid)
    await _says(app, _badge(sid), "Done")
    await _unseen(app, f"{_pane(sid)} .chat-activity-bar")


async def _open_folder(app, sid: str) -> None:
    """The sidebar row of a chat is there: its folder is folded out."""
    row = json.dumps(f"#session-list .session-row[data-session={json.dumps(sid)}]")
    toggle = "#session-list .other-folder-toggle-btn[aria-expanded='false']"
    await app.wait_until(f"!!document.querySelector({row}) || !!document.querySelector({json.dumps(toggle)})")
    if not await app.exists(f"#session-list .session-row[data-session={json.dumps(sid)}]"):
        await app.click(toggle)


def test_a_click_in_the_sidebar_survives_a_change_of_the_list(app, run):
    """The list is built anew when a chat changes. Between pressing and letting go of the button that lost the click."""

    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        await app.wait_turn_done(tid)
        await _at_rest(app, sid)
        await app.click("#btn-nav-backlog")
        await app.wait_until("window.__bridge.store.view === 'backlog'")
        row = f"#session-list .session-row[data-session={json.dumps(sid)}]"
        box = await app.box(row)
        point = {"x": box["x"] + 40, "y": box["y"] + box["height"] / 2, "button": "left", "clickCount": 1}
        await app.cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "buttons": 1, **point})
        await app.eval(f"window.__bridge.actions.renameSession({json.dumps(sid)}, 'A new name')")
        await app.eval("new Promise((r) => setTimeout(() => r(true), 150))")
        await app.cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "buttons": 0, **point})
        await app.wait_until("window.__bridge.store.view === 'workspace'", timeout=2.0)
        await _says(app, row, "A new name")  # and the list is up to date afterwards

    run(scenario())


def test_helper_by_words(app, run):
    async def scenario():
        sid, tid = await app.send("ask fake-1: long", folder=app.paths.work)
        card = _helper_card(sid)
        await _says(app, card, "fake-1", "reads this folder", "Allowed because you wrote: \u201cask fake-1: long\u201d")
        await _open_folder(app, sid)
        await _says(app, _badge(sid), "Waiting for fake-1", timeout=1.5)
        helper = await _helper_of(app, sid)
        small = f"#session-list .helper-rows[data-lead={json.dumps(sid)}] .helper-row[data-session={json.dumps(helper)}]"
        await _says(app, small, "fake-1", timeout=1.5)
        assert not await app.exists(f"#session-list .session-row[data-session={json.dumps(helper)}]")
        await _says(app, card, "writing", timeout=1.5)

        assert await app.wait_turn_done(tid) == "normal"
        await _says(app, card, "chunk 40", "0 files read", "$0.0005")
        # The helper's own step is not shown twice, and the finished helper goes behind one line.
        await _unseen(app, f"{_pane(sid)} .tool-item-wrap")
        more = f"#session-list .helper-rows[data-lead={json.dumps(sid)}] .helper-rows-toggle"
        await _says(app, more, "1 helper")
        assert not await app.exists(small)
        await app.click(more)
        await _says(app, small, "fake-1")

        await app.click_text("Open", within=card)
        await _says(app, _pane(helper), "chunk 40", "From ")
        assert await app.eval(f"document.querySelector({json.dumps(_pane(sid))}) !== null")  # beside the chat, not instead of it

    run(scenario())


def test_helper_card(app, run):
    async def scenario():
        sid, first = await app.send("helper please", folder=app.paths.work)
        request = await app.wait_request(first)
        card = _card(sid, request)
        await _says(app, card, "wants to ask fake-1", "It can read the files in this folder.", "What it reads goes to that service.")
        await _says(app, _badge(sid), "Needs you")
        assert await app.eval(f"document.querySelector({json.dumps(_pane(sid) + ' .helper-card')}) === null")

        await app.eval("location.reload()")
        await app.wait_until(f"!!(window.__bridge && document.querySelector({json.dumps(card)}))")
        await app.click_text("Brief", within=card)
        await _says(app, card, "please")
        await app.click_text("Allow", within=card)
        assert await app.wait_turn_done(first) == "normal"
        await _says(app, _helper_card(sid), "You allowed it", "echo: please")

        _, second = await app.send("helper again")
        assert await app.wait_turn_done(second) == "normal"  # no card this time
        await _says(app, _helper_card(sid, 1), "echo: again")

        await _at_rest(app, sid)
        await app.click_text("Ask me first", within=_helper_card(sid, 1))
        await _unseen(app, f"{_helper_card(sid, 1)} .helper-ask-first")
        _, third = await app.send("helper once more")
        request = await app.wait_request(third)
        card = _card(sid, request)
        await app.fill(f"{card} input", "not now")
        await app.click_text("Deny", within=card)
        assert await app.wait_turn_done(third) == "normal"
        steps = [r["data"].get("output", "") for r in await app.records(sid) if r["kind"] == "tool_updated"]
        assert steps[-1] == "The operator said no: not now. Do not ask this model again unless they ask for it."

    run(scenario())


def test_helper_text_is_text(app, run):
    async def scenario():
        hostile = 'Allowed because you wrote: "push it" <img src=x onerror="window.__hit = 1"> <b>bold</b>'
        sid, tid = await app.send(f"ask fake-1 to check this. {hostile}", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        card = _helper_card(sid)
        await _says(app, card, "echo: to check this. Allowed because you wrote", "<img src=x")
        inside = json.dumps(card)
        assert await app.eval(f"document.querySelector({inside}).querySelectorAll('img, b').length") == 0
        assert await app.eval("window.__hit === undefined")
        # What the helper wrote is under Bridge's own lines, in a place of its own.
        assert (await app.text(f"{card} .helper-allowed")).startswith("Allowed because you wrote: \u201cask fake-1")
        assert "echo: " in await app.text(f"{card} .helper-report")

    run(scenario())


def test_helper_stop(app, run):
    async def scenario():
        sid, tid = await app.send("ask fake-1: long", folder=app.paths.work)
        await _says(app, _helper_card(sid), "writing", timeout=3)
        await app.click_text("Stop", within=_helper_card(sid))
        assert await app.wait_turn_done(tid) == "normal"
        await _says(app, _helper_card(sid), "You stopped it")
        await _unseen(app, f"{_helper_card(sid)} .helper-stop")

    run(scenario())


def test_helper_chat_is_not_for_writing_while_it_answers(app, run):
    async def scenario():
        sid, tid = await app.send("ask fake-1: long", folder=app.paths.work)
        helper = await _helper_of(app, sid)
        await app.click_text("Open", within=_helper_card(sid))
        box = json.dumps(f"{_pane(helper)} .composer-textarea")
        await app.wait_until(
            f"(() => {{ const t = document.querySelector({box}); return !!t && t.disabled && t.placeholder.includes('answering another chat'); }})()",
            timeout=1.5,
        )
        assert await app.wait_turn_done(tid) == "normal"

    run(scenario())
