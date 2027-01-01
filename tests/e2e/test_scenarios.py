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
import os
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path

import aiohttp
import pytest

from bridge import share
from bridge.about_tools import about
from bridge.ledger import Ledger
from bridge.testkit import SandboxError
from tests.e2e.conftest import _RENDERED, _reset_layout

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


def test_the_page_has_the_words_and_fonts_of_its_system(app, run):
    async def scenario():
        assert await app.eval("document.documentElement.dataset.system ?? null") == (None if os.name == "nt" else "linux")
        said = await app.eval("[...document.querySelectorAll('[placeholder], option, .settings-help')].map((e) => `${e.placeholder ?? ''} ${e.textContent}`)")
        windows = [text for text in said if "\\" in text or "Notepad" in text or "File Explorer" in text]
        assert len(windows) >= 6 if os.name == "nt" else windows == []
        if os.name != "nt":  # Qt gives a button without a font of its own a serif one
            fonts = await app.eval("[...new Set([...document.querySelectorAll('button, input, select')].map((e) => getComputedStyle(e).fontFamily.split(',').at(-1).trim()))]")
            assert set(fonts) <= {"sans-serif", "monospace"}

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
    """ON-032, ON-034, ON-042: the limits of Claude, OpenCode Go and Codex show, and the statusline stays in its pane."""

    async def scenario():
        codex, claude = "codex: 5h 11% used · 7d 15% used · ~$38.30", "claude: 5h 11% used · 7d 15% used · $205.37"
        opencode = "opencode: 5h 11% used · 7d 15% used · month 4% used · ~$6.42"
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
                  opencode: {
                    quota_dollars: 6.42, unknown_turns: 0, turns: 80,
                    limits: { source: "live", as_of: 0, windows: [...windows, { label: "month", minutes: 43200, used_percent: 4, resets_at: 4102444800 }] },
                  },
                  codex: {
                    quota_dollars: 38.3, unknown_turns: 0, turns: 26,
                    limits: { source: "live", as_of: 0, windows },
                  },
                },
              });
              const says = document.querySelector(STATUSLINE).innerText;
              return [CODEX, CLAUDE, OPENCODE].every((text) => says.includes(text));
            })()""".replace("STATUSLINE", json.dumps(STATUSLINE)).replace("CODEX", json.dumps(codex)).replace("CLAUDE", json.dumps(claude)).replace("OPENCODE", json.dumps(opencode))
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
            for _ in range(10):  # on Linux a ring turns in steps, eight to a turn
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


# Builds an element for every rule of the page that moves something without end, and reads how it moves there. So a
# rule that is added later is looked at too. Rules inside @media are for people who want less motion.
_ENDLESS = """(() => {
  const found = {};
  const host = document.body.appendChild(document.createElement("div"));
  for (const sheet of document.styleSheets) for (const rule of sheet.cssRules) {
    if (!(rule instanceof CSSStyleRule) || !/animation[^;]*infinite/.test(rule.cssText)) continue;
    for (const selector of rule.selectorText.split(",").map((s) => s.trim())) {
      const [path, pseudo] = selector.split("::");
      let at = host;
      for (const part of path.split(/\\s+/)) {
        at = at.appendChild(document.createElement("div"));
        for (const [, name] of part.matchAll(/\\.([\\w-]+)/g)) at.classList.add(name);
        for (const [, name, value] of part.matchAll(/\\[([\\w-]+)="([^"]*)"\\]/g)) at.setAttribute(name, value);
      }
      found[selector] = at.getAnimations({ subtree: true })
        .filter((a) => a.effect.pseudoElement === (pseudo ? "::" + pseudo : null) && a.effect.getTiming().iterations === Infinity)
        .map((a) => {
          const paces = a.effect.getKeyframes().slice(0, -1).map((k) => /^steps\\((\\d+)/.exec(k.easing));
          if (paces.includes(null)) return "smooth";
          return paces.reduce((n, pace) => n + Number(pace[1]), 0) / (a.effect.getTiming().duration / 1000);
        });
    }
  }
  host.remove();
  return found;
})()"""


def test_what_moves_without_end_takes_few_pictures_on_linux(app, run):
    """Bridge's window is drawn there without the graphics card, so each picture costs the processor: smooth
    animations took more than a whole core while one chat worked, and three while it waited (ON-044)."""

    async def scenario():
        system = await app.eval("document.documentElement.dataset.system ?? null")
        try:
            await app.eval("delete document.documentElement.dataset.system")
            windows = await app.eval(_ENDLESS)
            await app.eval("document.documentElement.dataset.system = 'linux'")
            linux = await app.eval(_ENDLESS)
        finally:
            await app.eval(
                f"(s => {{ if (s) document.documentElement.dataset.system = s; else delete document.documentElement.dataset.system; }})({json.dumps(system)})"
            )
        assert {".chat-activity-spinner", '.pane[data-state="waiting"]', ".agent-banner.is-running .agent-banner-scan"} <= set(windows)
        assert {selector: paces for selector, paces in windows.items() if paces != ["smooth"]} == {}  # as it always was
        assert {selector: paces for selector, paces in linux.items() if any(pace == "smooth" or pace > 9 for pace in paces)} == {}
        # Only what is as wide as a pane stands still. A ring that did would read as a chat that hangs (ON-029).
        assert {selector for selector, paces in linux.items() if not paces} == {
            '.pane[data-state="working"]::before',
            '.pane[data-state="starting"]::before',
            '.pane[data-state="waiting"]',
            ".chat-activity-scan",
            ".agent-banner.is-running .agent-banner-scan",
        }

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


def test_a_plan_taken_as_a_message_is_approved_with_the_button(app, run):
    async def scenario():
        sid, tid = await app.send("msgplan", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        plan, question = [r["data"] for r in await app.records(sid) if r["kind"] == "request_opened"]
        await app.click_text("Approve", within=_card(sid, plan))
        await app.wait_until(f"!!document.querySelector({json.dumps(_card(sid, plan) + '.resolved')})")
        await _wait_chat(app, sid, "Plan approved")
        records = await app.records(sid)
        closed = [r["data"] for r in records if r["kind"] == "request_closed"]
        assert closed == [{"request_id": plan["request_id"], "outcome": "approved", "by": "operator"}]
        assert [r["data"]["blocks"][0]["text"] for r in records if r["kind"] == "user_message"] == ["msgplan", "Approved."]
        assert await app.exists(_card(sid, question) + ":not(.resolved)")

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
    """Wait until the message boxes, pane by pane, hold these texts, and the page has drawn the panes there are: a closed
    box throws its text away only when it goes."""
    try:
        await app.wait_until(f"{_RENDERED} && JSON.stringify({_BOXES}) === {json.dumps(json.dumps(list(expected), separators=(',', ':')))}")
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


def test_a_closed_box_stays_closed_when_the_page_draws_late(app, run):
    """A box that is filled sizes itself at the next picture. Closed before that, it must not keep its text again."""

    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        assert await app.wait_turn_done(tid) == "normal"
        await _reset_layout(app)
        await app.eval(f"{_DO}.splitPane()")
        await app.wait_until("document.querySelectorAll('.pane .composer-textarea').length === 2")
        await _type_in(app, 1, "text C")
        await app.eval(f"{_DO}.assignSessionToPane(1, {json.dumps(sid)})")
        await _boxes(app, "", "")
        await app.eval("window.__frame = window.requestAnimationFrame, window.requestAnimationFrame = (f) => setTimeout(() => window.__frame(f), 400), true")
        try:
            await app.eval(f"{_DO}.assignSessionToPane(1, null)")
            await _boxes(app, "", "text C")
            await app.eval(f"{_DO}.closePane(1)")
            await _boxes(app, "")
            await asyncio.sleep(1.0)
            await app.eval(f"{_DO}.splitPane()")
            await _boxes(app, "", "")
        finally:
            await app.eval("window.requestAnimationFrame = window.__frame, true")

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
    try:
        await app.wait_until(
            f"(() => {{ const e = document.querySelector({json.dumps(selector)}); const says = e ? e.innerText.toLowerCase() : ''; "
            f"return {json.dumps([t.lower() for t in texts])}.every((t) => says.includes(t)); }})()",
            timeout=timeout,
        )
    except SandboxError:
        shown = await app.eval(f"document.querySelector({json.dumps(selector)})?.innerText")
        raise AssertionError(f"{selector} does not say {texts} but {shown!r}") from None


async def _places(app, selector: str) -> dict[str, list[int]]:
    """Where the buttons in an element are, by their text."""
    return await app.eval(
        f"Object.fromEntries(Array.from(document.querySelectorAll({json.dumps(selector + ' button')})).filter((b) => b.offsetParent)"
        ".map((b) => [b.textContent, [Math.round(b.getBoundingClientRect().x), Math.round(b.getBoundingClientRect().y)]]))"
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


# ---- work that is handed over (ON-039): helpers.js (its card, the report's line), header.js (who does the coding work), settings.js ----


@pytest.fixture
def repo(app) -> Path:
    """A repository of its own, because only then what a helper changed is recorded."""
    folder = app.paths.root / f"repo-{uuid.uuid4().hex[:6]}"
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    return folder


async def _choose(app, selector: str, label: str) -> None:
    """Choose in a list by the text of the entry, once it is there."""
    entry = f"Array.from(document.querySelector({json.dumps(selector)})?.options || []).find((o) => o.textContent === {json.dumps(label)})"
    await app.wait_until(f"!!{entry}")
    await app.eval(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); e.value = {entry}.value; e.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()")


def test_work(app, run, repo):
    async def scenario():
        sid, tid = await app.send("Use fake-1 for this.", folder=repo)
        await app.wait_turn_done(tid)
        _, tid = await app.send("work fake-1: Write 3 lines, slowly for 3 s\npytest -q")
        card = _helper_card(sid)
        await _says(app, card, "fake-1", "works in this folder", "Allowed because you wrote: \u201cUse fake-1 for this.\u201d", "Working")
        assert await app.wait_turn_done(tid) == "normal"  # the chat does not wait in its turn
        await _open_folder(app, sid)
        await _says(app, _badge(sid), "Waiting for fake-1", timeout=1.5)
        _, talk = await app.send("hi")
        assert await app.wait_turn_done(talk) == "normal"
        await _says(app, _badge(sid), "Waiting for fake-1", timeout=1.5)
        await _unseen(app, f"{_pane(sid)} .tool-item-wrap")  # the card says everything the step would

        await _says(app, card, "Done: Write 3 lines", "1 file changed (+3 -0)", "check passed", "1 command", "$0.0005")
        assert await app.eval(f"document.querySelector({json.dumps(card)}).dataset.state") == "done"
        report = f"{_pane(sid)} .msg-report"
        await _says(app, report, "Report from fake-1")
        await _says(app, _badge(sid), "Done")  # its turn is over, and nothing moves under the mouse any more
        await app.click_text("Files", within=card)
        await _says(app, card, "worked.txt", "+3")
        assert "Changes to the code" not in await app.text(report)
        await app.click(f"{report} summary")
        await _says(app, report, "Changes to the code:", "+1: Write 3 lines")
        await app.click(f"{_pane(sid)} .composer-textarea")
        await app.press("ArrowUp")
        await app.wait_until(f"document.querySelector({json.dumps(_pane(sid) + ' .composer-textarea')}).value === 'hi'")

    run(scenario())


def test_work_card(app, run, repo):
    async def scenario():
        sid, tid = await app.send("work fake-1: Write 2 lines\npytest -q", folder=repo)
        request = await app.wait_request(tid)
        card = _card(sid, request)
        may = "It can edit files and run commands in this folder, but not commit, push, install packages or use the web. What it reads goes to that service."
        await _says(app, card, "Give work to another model?", "wants to give work to fake-1", may, "Done when this passes: pytest -q")
        await app.eval("location.reload()")
        await app.wait_until(f"!!(window.__bridge && document.querySelector({json.dumps(card)}))")
        await app.click_text("Brief", within=card)
        await _says(app, card, "Write 2 lines")
        await app.click_text("Allow", within=card)
        assert await app.wait_turn_done(tid) == "normal"
        await _says(app, _helper_card(sid), "You allowed it", "1 file changed (+2 -0)", "check passed")

    run(scenario())


def test_work_review(app, run, repo):
    async def scenario():
        sid, tid = await app.send("Use fake-1 for this and have fake-2 review it.", folder=repo)
        await app.wait_turn_done(tid)
        _, tid = await app.send("work fake-1 + fake-2: Write 30 lines. The review waits for 2 s.\npytest -q")
        await app.wait_turn_done(tid)
        card = _helper_card(sid)
        await _says(app, card, "fake-2 reviews the changes")
        await _open_folder(app, sid)
        rows = f"#session-list .helper-rows[data-lead={json.dumps(sid)}]"
        log = {r["kind"]: r["data"] for r in await app.records(sid)}
        for helper, name, doing in ((log["helper_call"]["helper_id"], "fake-1", "Waiting"), (log["helper_review"]["reviewer_id"], "fake-2", "Working")):  # as on the deck
            await _says(app, f"{rows} .helper-row[data-session={json.dumps(helper)}]", name, doing, timeout=1.5)
        await _says(app, _badge(sid), "Waiting for fake-1", timeout=1.5)
        await _says(app, card, "check passed \u00b7 reviewed by fake-2", "Done: Another model reviewed your changes.")
        await _says(app, _badge(sid), "Done")  # the turn of the report is over, and nothing moves under the mouse any more
        await app.click_text("What fake-2 found", within=card)
        await _says(app, card, "worked.txt, line 1: it does not say when.")
        points = await app.box(f"{card} .helper-details .helper-report")
        assert (await app.box(f"{card} .helper-details .helper-report li"))["x"] >= points["x"] + 18  # room for its number

        _, tid = await app.send("use fake-1 + fake-2 here")
        await app.wait_turn_done(tid)
        await _says(app, f"{_pane(sid)} .pane-worker", "Coding work goes to fake-1, reviewed by fake-2")

    run(scenario())


def test_worker_of_a_chat(app, run):
    async def scenario():
        sid, tid = await app.send("use fake-1 here", folder=app.paths.work)
        request = await app.wait_request(tid)
        card, line = _card(sid, request), f"{_pane(sid)} .pane-worker"
        await _says(app, card, "wants fake-1 through Fake adapter to do the coding work in this chat")
        await _unseen(app, line)
        await app.click_text("Allow", within=card)
        assert await app.wait_turn_done(tid) == "normal"
        await _says(app, line, "Coding work goes to fake-1")
        await app.eval("location.reload()")
        await app.wait_until(f"!!(window.__bridge && document.querySelector({json.dumps(line)}))")
        await _says(app, line, "Coding work goes to fake-1")
        _, tid = await app.send("work fake-1: Write 2 lines")  # with Bridge's reminder in front
        await app.wait_turn_done(tid)
        await _says(app, _helper_card(sid), "Done: Write 2 lines", "no check", "Bridge could not record what changed: this folder is no git repository")
        await _says(app, _pane(sid), "Report from fake-1")
        await _choose(app, f"{_pane(sid)} select[data-opt-name=mode]", "Default")
        await _says(app, line, "once this chat is in Auto")
        await _choose(app, f"{_pane(sid)} select[data-opt-name=mode]", "Auto")
        await app.wait_until(f"!document.querySelector({json.dumps(line)}).innerText.includes('once')")  # the line is built anew
        await app.click_text("End", within=line)
        await _unseen(app, line)
        _, tid = await app.send("hello")
        await app.wait_turn_done(tid)
        said = [r["data"] for r in await app.records(sid) if r["kind"] == "user_message"]
        assert "preface" not in said[-1]

    run(scenario())


def test_a_change_during_a_turn_says_when_it_applies(app, run):
    """ON-058: Codex finishes a turn with the settings it began with. The fake tool is described like it here."""
    note = about("codex").change_note
    toasts = "[...document.querySelectorAll('.toast')].map((t) => t.textContent)"

    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        await app.wait_turn_done(tid)
        mode = f"{_pane(sid)} select[data-opt-name=mode]"

        async def change(label: str) -> list[str]:
            await app.eval("document.querySelectorAll('.toast').forEach((t) => t.remove())")
            before = len([r for r in await app.records(sid) if r["kind"] == "options"])
            await _choose(app, mode, label)
            async with asyncio.timeout(10):  # the list may be built anew, and be enabled, before the change is through
                while len([r for r in await app.records(sid) if r["kind"] == "options"]) == before:
                    await asyncio.sleep(0.01)
            await app.wait_until(f"!document.querySelector({json.dumps(mode)}).disabled")
            await asyncio.sleep(0.2)
            assert len([r for r in await app.records(sid) if r["kind"] == "options"]) == before + 1
            return await app.eval(toasts)

        await app.eval(f"window.__bridge.store.harnesses.fake.about.change_note = {json.dumps(note)}")
        try:
            assert await change("Default") == []  # no turn is running
            _, tid = await app.send("perm")
            request = await app.wait_request(tid)
            assert await change("Auto") == [note]
            await app.eval("window.__bridge.store.harnesses.fake.about.change_note = null")
            assert await change("Default") == []  # a tool that takes a change at once
            await app.click_text("Allow", within=_card(sid, request))
            await app.wait_turn_done(tid)
        finally:
            await app.eval("window.__bridge.store.harnesses.fake.about.change_note = null")

    run(scenario())


def test_worker_setting(app, run):
    async def scenario():
        old, tid = await app.send("hi", folder=app.paths.work)
        await app.wait_turn_done(tid)
        try:
            await app.click("#btn-open-settings")
            await app.wait_until("!document.querySelector('#settings-modal').hidden")
            await _says(app, "#settings-modal", "Coding work in new Claude chats", "Claude hands over what does not need it, and checks what comes back.")
            await _unseen(app, "#set-work-reviewer")
            await _choose(app, "#set-work-model", "fake-1")
            await _choose(app, "#set-work-effort", "High")
            await _says(app, "#settings-modal", "Reviewed first by", "It finds mistakes before Claude looks, and takes a few minutes more for each piece.")
            assert await app.eval("Array.from(document.querySelector('#set-work-reviewer').options).map((o) => o.textContent).join()") == "Nobody,fake-2"
            await _choose(app, "#set-work-reviewer", "fake-2")
            await app.click("#btn-settings-save")
            await app.wait_until("document.querySelector('#settings-modal').hidden")

            new, tid = await app.send("hello", folder=app.paths.work)
            await app.wait_turn_done(tid)
            await _says(app, f"{_pane(new)} .pane-worker", "Coding work goes to fake-1, high, reviewed by fake-2")
            assert await app.eval(f"window.__bridge.store.sessions.get({json.dumps(old)}).worker") is None

            await app.click("#btn-open-settings")  # what was saved is what the dialog shows
            await app.wait_until("!document.querySelector('#settings-modal').hidden")
            await app.wait_until("document.querySelector('#set-work-model')?.selectedOptions[0]?.textContent === 'fake-1' && document.querySelector('#set-work-reviewer').selectedOptions[0].textContent === 'fake-2'")
            await _choose(app, "#set-work-model", "Claude does it")
            await _unseen(app, "#set-work-effort, #set-work-reviewer")
            await app.click("#btn-settings-save")
            await app.wait_until("document.querySelector('#settings-modal').hidden")
            assert await app.eval("window.__bridge.store.settings.new_chat_worker") is None
        finally:
            await app.eval("window.__bridge.actions.saveSettings({ new_chat_worker: null })")

    run(scenario())


def test_work_stop(app, run, repo):
    async def scenario():
        sid, tid = await app.send("Use fake-1 for this.", folder=repo)
        await app.wait_turn_done(tid)
        _, tid = await app.send("work fake-1: Write 3 lines, slowly for 60 s")
        await app.wait_turn_done(tid)
        card = _helper_card(sid)
        helper = await _helper_of(app, sid)
        await app.click_text("Open", within=card)
        box = json.dumps(f"{_pane(helper)} .composer-textarea")
        await app.wait_until(f"(() => {{ const t = document.querySelector({box}); return !!t && t.disabled && t.placeholder.includes('working for another chat'); }})()")
        await app.click_text("Stop", within=card)
        await _says(app, card, "You stopped it", "1 file changed (+3 -0)", "gets this with your next message, or after it when that is a command.")
        await _unseen(app, f"{card} .helper-stop")
        await app.click(f"{_pane(sid)} .composer-textarea")
        _, tid = await app.send("Go on")
        await app.wait_turn_done(tid)
        message = f"{_pane(sid)} .msg-user:has(.msg-report)"
        await _says(app, message, "Report from fake-1", "Go on")
        await app.wait_until(f"!document.querySelector({json.dumps(card)}).innerText.includes('your next message')")

    run(scenario())


def test_work_text_is_text(app, run, repo):
    async def scenario():
        hostile = '<img src=x onerror="window.__hit = 1"> <b>bold</b>'
        sid, tid = await app.send("Use fake-1 for this.", folder=repo)
        await app.wait_turn_done(tid)
        _, tid = await app.send(f"work fake-1: Do it {hostile} and `npm install {hostile}`")
        await app.wait_turn_done(tid)
        card, report = _helper_card(sid), f"{_pane(sid)} .msg-report"
        await _says(app, card, "Done: Do it <img src=x", "npm install <img src=x")
        await _says(app, report, "Report from fake-1")
        # Names that Windows would not take for a file, and what else comes from outside.
        data = {
            "question": (await app.records(sid))[-1]["data"].get("question", "") or "none", "outcome": "done", "text": hostile, "cut": False, "reason": None, "seconds": 61, "check": "failed", "check_output": hostile,
            "files": [[f"{hostile}.txt", 1, 2]], "not_recorded": None, "left_out": [hostile], "meanwhile": [hostile], "review": {"model_label": hostile, "state": "failed", "reason": hostile},
            "seen": {"commands": 1, "commands_failed": 1, "refused": [[hostile, hostile]], "dollars": None, "dollars_source": None},
        }
        await app.eval(
            "(async () => { const { applyRecord, store } = await import('./js/store.js'); const log = store.logs.get(" + json.dumps(sid) + ");"
            " const data = " + json.dumps(data) + "; data.question = 'hostile';"
            " const call = { ...log.helpersById.values().next().value.data, question: 'hostile', tool_id: null, model_label: data.text, harness_label: data.text, sentence: data.text, check: data.text };"
            " const at = (n) => ({ seq: log.lastSeq + n, ts: Date.now() / 1000, turn_id: null, parent_id: null });"
            " const review = { question: 'hostile', reviewer_id: 'x', model_label: data.text, state: 'done', text: data.text };"
            " applyRecord(" + json.dumps(sid) + ", { ...at(1), kind: 'helper_call', data: call });"
            " applyRecord(" + json.dumps(sid) + ", { ...at(1), kind: 'helper_review', data: review });"
            " applyRecord(" + json.dumps(sid) + ", { ...at(1), kind: 'helper_report', data }); })()"
        )
        second = _helper_card(sid, 1)
        await _says(app, second, "check failed", "cost unknown")
        await app.eval(f"document.querySelectorAll({json.dumps(_pane(sid) + ' details')}).forEach((d) => {{ d.open = true; }})")
        for place in (card, second, report):
            assert await app.eval(f"document.querySelector({json.dumps(place)}).querySelectorAll('img, b').length") == 0
        assert await app.eval("window.__hit === undefined")

    run(scenario())


def test_a_new_page_would_lose_what_is_attached_even_out_of_sight(app, run):
    """ON-045: the window asks this before it gets a fresh engine. A zoomed pane takes the others out of the page."""

    async def scenario():
        ask = "window.__bridge.wouldLose()"
        await app.wait_until(f"{ask} === null", timeout=12.0)  # the test before this one may have typed
        await app.eval(
            """(() => {
              const files = new DataTransfer();
              files.items.add(new File([new Uint8Array([137, 80, 78, 71])], "a.png", { type: "image/png" }));
              document.querySelector(".pane .composer-textarea").dispatchEvent(
                new DragEvent("drop", { dataTransfer: files, bubbles: true, cancelable: true }));
            })()"""
        )
        held = {"what": "an attached file or picture", "passing": False}
        await app.wait_until(f"!!{ask}", timeout=5.0)
        assert await app.eval(ask) == held
        await app.click_text("+ Split")
        await app.wait_until("document.querySelectorAll('#main-area .pane').length === 2", timeout=5.0)
        await app.click('.pane[data-pane-index="1"] .pane-zoom-btn')
        await app.wait_until("document.querySelectorAll('#main-area .pane').length === 1", timeout=5.0)
        assert await app.eval("document.querySelector('.composer-attachments:not([hidden])')") is None
        assert await app.eval(ask) == held
        await app.click(".pane-zoom-btn")
        await app.wait_until("document.querySelectorAll('#main-area .pane').length === 2", timeout=5.0)
        await app.click(".composer-attachments:not([hidden]) button")
        assert await app.eval(ask) is None

    run(scenario())


# Answers in the service's place where that would ask GitHub, or close Bridge. What it was asked is in `__asked`.
_NO_REAL_UPDATE = """(() => {
  const ws = window.__bridge.actions.ws, store = window.__bridge.store, real = ws.call;
  window.__asked = [];
  window.__answers = {};
  ws.call = (op, params) => {
    if (op === "save_settings") {
      window.__asked.push([op, params]);
      return Promise.resolve({ settings: { ...store.settings, ...params.patch } });
    }
    if (!["install_update", "restart"].includes(op)) return real(op, params);
    window.__asked.push([op, params]);
    return window.__answers[op] ? Promise.reject(new Error(window.__answers[op])) : Promise.resolve({});
  };
  window.__undo = () => { ws.call = real; };
})()"""


def test_a_newer_bridge_is_offered(app, run):
    """ON-044: the bar above the panes, from the first word to the restart."""
    ready = {"kind": "ready", "said": "A newer Bridge is ready.", "sha": "abc", "titles": ["Say hello", "<img src=x onerror=window.__hit=1>"], "at": time.time()}
    bar = "#update-bar"

    def press(name: str) -> str:
        return f'{bar} button[data-do="{name}"]'

    async def asked(op: str) -> list[dict]:
        return [params for name, params in await app.eval("window.__asked") if name == op]

    async def scenario():
        async def told(**state) -> None:
            await app.eval(f"window.__bridge.computersCtrl.frame({json.dumps({'state': {**ready, **state} if state != {'kind': None} else None})})")

        await app.eval(_NO_REAL_UPDATE)
        try:
            assert await app.eval(f"document.querySelector('{bar}').hidden") is True
            await told(kind="blocked", said="It is on the branch work.")
            assert await app.eval(f"document.querySelector('{bar}').hidden") is True
            await told()
            await _says(app, bar, "A newer Bridge is ready.", "What is new", "Update and restart", "Later")
            assert "Say hello" not in await app.text(bar)
            await app.click("#btn-update-news")
            await _says(app, bar, "Say hello", "<img src=x onerror=window.__hit=1>")
            assert await app.eval("window.__hit === undefined && !document.querySelector('#update-bar img')")
            above = "(() => { const a = document.querySelector('#update-bar').getBoundingClientRect(), b = document.querySelector('#workspace-view').getBoundingClientRect(), m = document.querySelector('#main-area').getBoundingClientRect(); return a.bottom <= b.top && b.bottom <= m.bottom && a.width > 200 && b.height > 300; })()"
            assert await app.eval(above)
            await app.click("#btn-update-news")
            await app.click(press("later"))
            assert await app.eval(f"document.querySelector('{bar}').hidden") is True
            await told()  # a later look finds the same one
            assert await app.eval(f"document.querySelector('{bar}').hidden") is True
            await told(sha="def")
            await _says(app, bar, "A newer Bridge is ready.")

            # The page is drawn anew all the time while chats are at work. A button that is replaced under the mouse takes no click.
            await app.eval(f"window.__button = document.querySelector('{press('install')}')")
            await app.eval("import('./js/store.js').then((m) => { m.notify(); return new Promise((done) => setTimeout(done, 300)); })")
            assert await app.eval(f"window.__button === document.querySelector('{press('install')}')")

            # A chat is at work, though its turn is over: it asks first, and nothing has begun.
            sid, tid = await app.send("background", folder=app.paths.work)
            await app.wait_turn_done(tid)
            await app.wait_until(f"{_state(sid)} === 'idle' && document.querySelector('#sessions-list, #sidebar').innerText.toLowerCase().includes('waiting for a command')")
            await app.click(press("install"))
            await _says(app, bar, "1 chat is at work. A restart stops it, and you can go on with it afterwards.", "Restart anyway", "Not now")
            await app.click(press("not-now"))
            await _says(app, bar, "A newer Bridge is ready.")
            assert await asked("install_update") == []
            await app.click(press("install"))
            await app.click(press("anyway"))
            await app.wait_until("window.__asked.length === 1")
            assert await asked("install_update") == [{"sha": "def", "anyway": 1}]

            # It takes a while, and does not work at first.
            await told(kind="installing", sha="def", said="Getting the newer Bridge. That can take some minutes.")
            await _says(app, bar, "Getting the newer Bridge.")
            assert await app.eval(f"document.querySelector('{press('install')}').disabled && document.querySelector('{press('later')}').disabled")
            await told(kind="failed", sha="def", said="The newer Bridge could not be installed: its packages are not to be had.")
            await _says(app, bar, "its packages are not to be had", "Try again")
            await app.click(press("install"))
            await app.click(press("anyway"))
            await app.wait_until("window.__asked.length === 2")
            await told(kind="installing", sha="def")
            await told(kind="installed", sha="", titles=[], said="The newer Bridge is in place. It runs from the next start on.")
            await app.wait_until("window.__asked.length === 3")  # by itself, as agreed
            assert await asked("restart") == [{"anyway": 1}]
            await _says(app, bar, "Bridge opens again in a moment.")
            await app.click(f"{_pane(sid)} .pane-stop-btn")
            await app.wait_until(f"{_state(sid)} === 'stopped'")
            await _reset_layout(app)

            # A picture that was attached meanwhile would be lost, and it says so.
            await told()
            await told(kind=None)
            await told(sha="ghi")
            await app.click(press("install"))
            await app.wait_until("window.__asked.length === 4")
            assert (await asked("install_update"))[-1] == {"sha": "ghi", "anyway": 0}
            await app.eval(
                """(() => { const files = new DataTransfer(); files.items.add(new File([new Uint8Array([137, 80, 78, 71])], "a.png", { type: "image/png" }));
                  document.querySelector(".pane .composer-textarea").dispatchEvent(new DragEvent("drop", { dataTransfer: files, bubbles: true, cancelable: true })); })()"""
            )
            await app.wait_until("!!document.querySelector('.composer-attachments:not([hidden])')")
            await told(kind="installed", sha="", titles=[], said="The newer Bridge is in place.")
            await _says(app, bar, "A restart would lose an attached file or picture.")
            assert len(await asked("restart")) == 1
            await app.click(".composer-attachments:not([hidden]) button")
            await app.click(press("not-now"))
            await app.eval("window.__answers.restart = 'Quit Bridge and start it again. It cannot do that by itself here.'")
            await app.wait_until("window.__bridge.wouldLose() === null", timeout=12.0)
            await app.click(press("restart"))
            await _says(app, bar, "Quit Bridge and start it again. It cannot do that by itself here.", "Restart now")
        finally:
            await told(kind=None)
            await app.eval("window.__undo()")

    run(scenario())


def test_the_setting_for_newer_versions(app, run):
    async def scenario():
        await app.eval(_NO_REAL_UPDATE)
        try:
            await app.click("#btn-open-settings")
            await app.wait_until("!document.querySelector('#settings-modal').hidden")
            await _says(app, "#set-computers", "Computers", "Tell me about newer versions", "its tests passed on Windows and on Linux")
            assert await app.eval("document.querySelector('#set-look-for-updates').checked") is False
            await _unseen(app, "#set-updates-said")
            await app.click("#set-look-for-updates")
            await app.click("#btn-settings-save")
            await app.wait_until("document.querySelector('#settings-modal').hidden")
            [[_op, params]] = await app.eval("window.__asked")
            assert params["patch"]["look_for_updates"] is True
            await app.eval(f"window.__bridge.computersCtrl.frame({json.dumps({'state': {'kind': 'none', 'said': 'This is the newest version.', 'sha': '', 'titles': [], 'at': time.time()}})})")
            assert "This is the newest version. (as of " in await app.eval("document.querySelector('#set-updates-said').textContent")
        finally:
            await app.eval("window.__undo()")
            await app.eval("window.__bridge.computersCtrl.frame({ state: null })")
            await app.eval("window.__bridge.actions.loadSettings().then(() => window.__bridge.computersCtrl.render())")

    run(scenario())


def test_the_usage_of_two_computers(app, run):
    """ON-044. The figures of the other computer are put where a swap leaves them. Nobody is asked."""
    now = datetime.now()
    name = "tower<b>x</b>"
    total = {"dollars": 40.0, "quota_dollars": 0.25, "unknown_turns": 0, "turns": 2}
    figures = {
        "version": share.VERSION, "computer": "f" * 32, "name": name, "at": now.timestamp(), "month": f"{now:%Y-%m}", "today": f"{now:%Y-%m-%d}",
        "month_by_harness": {"claude": {"dollars": 40.0, "unknown_turns": 0, "turns": 1}, "codex": {"quota_dollars": 0.25, "unknown_turns": 0, "turns": 1}}, "month_total": total, "today_total": total,
        "turns": [
            [1, now.timestamp(), "claude", "claude-x", "high", "/home/op/far away", 10, 2, 0, 0, 0, 40.0, "reported"],
            [2, now.timestamp(), "codex", "gpt-x", None, "/home/op/far away", 10, 2, 0, 0, 0, 0.25, "subscription"],
        ],
    }

    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)  # something of this computer's own
        await app.wait_turn_done(tid)
        ledger = Ledger(app.paths.data / "ledger.sqlite", Path(share.__file__).with_name("prices.json"))
        try:
            await app.click("#btn-nav-usage")
            await _says(app, "#usage-view", "Usage & Spend", "fake")
            assert await app.eval("document.querySelector('#usage-computers').hidden") is True
            assert await app.eval("document.querySelector('#btn-nav-usage').title") == ""
            alone = await _places(app, ".usage-header")
            assert share.take(ledger, app.paths.data, figures) is True
            await app.click_text("Refresh", within="#usage-view")
            await _says(app, "#usage-computers", "All computers", "This computer", name)
            await _says(app, "#usage-by-harness", "fake", "claude", "codex", "$40.00")
            await _says(app, "#usage-by-folder", "/home/op/far away")
            await _says(app, "#usage-view .usage-subtitle", "on all your computers", f"The figures of {name} are as of")
            assert await app.eval("document.querySelectorAll('#usage-view b').length") == 0
            await app.wait_until("document.querySelector('#btn-nav-usage').title !== ''", timeout=5.0)  # with the next frame
            title = await app.eval("document.querySelector('#btn-nav-usage').title")
            assert title.startswith("this computer $0.0") and f" · {name} $40.00 (as of " in title, title

            # The text beside the buttons grows and shrinks. A button that moves with it is gone when a second click comes.
            both = await _places(app, ".usage-header")
            assert {text: both[text] for text in alone} == alone
            for size in ("maxHeight = '200px'", "minHeight = '5000px'"):  # with and without the bar at the side, which many rows bring
                await app.eval(f"void (document.querySelector('#usage-view').style.{size})")
                assert await _places(app, ".usage-header") == both, size
            await app.eval("document.querySelector('#usage-view').removeAttribute('style')")

            await app.click_text("This computer", within="#usage-computers")
            await app.wait_until("!document.querySelector('#usage-by-harness').innerText.includes('claude')")
            await _says(app, "#usage-by-harness", "fake")
            assert await _places(app, ".usage-header") == both
            assert await app.eval("document.activeElement.textContent") == "This computer"  # for whoever goes on with the keys
            await app.click_text(name, within="#usage-computers")
            await _says(app, "#usage-by-harness", "claude", "codex", "~$0.25")
            assert "fake" not in await app.text("#usage-by-harness")
            await _says(app, "#usage-view .usage-subtitle", f"on {name}")
            await app.click("#btn-nav-usage")
            await _says(app, f"{_pane(sid)} .composer-statusline", "claude: $40.00", "codex: ~$0.25")

            await app.click("#btn-open-settings")
            await app.wait_until("!document.querySelector('#settings-modal').hidden")
            await _says(app, "#set-computers", "Count the usage of another computer too (optional)".upper(), f"Counted together with {name}, which asks this computer.")
            await app.eval("(() => { const i = document.querySelector('#set-other-computer'); i.value = '-oProxyCommand=x'; i.dispatchEvent(new Event('input', { bubbles: true })); })()")
            await app.click("#btn-settings-save")
            await _says(app, "#set-error", "other_computer must be an address for ssh")
            assert await app.eval("window.__bridge.store.settings.other_computer") == ""
            await app.click("#btn-settings-cancel")
        finally:
            share.forget(app.paths.data)
            await app.eval("window.__bridge.actions.saveSettings({ monthly_spend_cap: null })")  # it reads the sums anew
        await app.wait_until("window.__bridge.store.usageSummary.computers.length === 0", timeout=5.0)
        await app.wait_until("document.querySelector('#btn-nav-usage').title === ''", timeout=5.0)

    run(scenario())


def test_a_used_up_claude_limit_is_one_calm_message(app, run):
    async def scenario():
        sid, turn = await app.send("limit", folder=app.paths.work)
        assert await app.wait_turn_done(turn) == "failed"
        await _wait_chat(app, sid, "Your Claude 5-hour limit is used up.")

        pane = json.dumps(_pane(sid))
        cards = await app.eval(
            f"[...document.querySelector({pane}).querySelectorAll('.chat-scroll .error-card')].map((c) => ({{"
            "text: c.textContent, raw: !!c.querySelector('.error-raw'), border: getComputedStyle(c).borderTopColor}))"
        )
        assert len(cards) == 1 and not cards[0]["raw"]
        assert cards[0]["text"].startswith("Plan limit") and "It starts anew at " in cards[0]["text"]
        assert await app.eval(f"document.querySelector({pane}).querySelectorAll('.turn-note').length") == 0
        danger = await app.eval("(() => { const e = document.createElement('i'); e.style.color = 'var(--danger)'; document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; })()")
        assert cards[0]["border"] != danger

        # Once the limit starts anew the chat is used as before: resumed, then written to.
        await app.click_text("Resume", within=_pane(sid))
        await app.wait_until(f"{_state(sid)} === 'idle'")
        await app.click(f"{_pane(sid)} .composer-textarea")
        _, again = await app.send("after the limit")
        assert await app.wait_turn_done(again) == "normal"
        await _wait_chat(app, sid, "echo: after the limit")

    run(scenario())


def test_agy_quota_windows(app, run):
    async def scenario():
        await app.eval("""(() => {
          const ws = window.__bridge.actions.ws, call = ws.call;
          window.__undo = () => { ws.call = call; };
          ws.call = async (op, ...args) => {
            const result = await call.call(ws, op, ...args);
            if (op === "usage_summary") result.month_by_harness.agy = {
              limits: {source: "live", as_of: Date.now()/1000, windows: [
                {label: "Gemini Models · weekly", group: "Gemini Models", window: "weekly", minutes: 10080, used_percent: null, resets_at: null},
                {label: "Gemini Models · 5h", group: "Gemini Models", window: "5h", minutes: 300, used_percent: 22.94, resets_at: Date.now()/1000 + 3600},
                {label: "Claude and GPT models · weekly", group: "Claude and GPT models", window: "weekly", minutes: 10080, used_percent: 0, resets_at: null},
                {label: "Claude and GPT models · 5h", group: "Claude and GPT models", window: "5h", minutes: 300, used_percent: 0, resets_at: null}
              ]}
            };
            return result;
          };
        })()""")
        try:
            await app.click("#btn-nav-usage")
            try:
                await _says(app, "#usage-agy-limits", "Gemini Models", "22.94% used", "Resets", "weekly", "—", "Claude and GPT models")
                assert await app.eval("document.querySelector('#usage-agy-limits').offsetHeight > 0")
            finally:
                await app.click("#btn-nav-usage")
            # Back in the chat, the status line has what the Usage page had.
            await app.send("limits", folder=app.paths.work)
            shown = (
                "[...document.querySelectorAll('.sl-month-agy')].find((e) => e.offsetWidth > 0 && e.textContent"
                ".startsWith('agy: Gemini 5h 23% used · weekly — · other 5h 0% · weekly 0% used · ~'))"
            )
            await app.wait_until(f"!!{shown}")
            # Nothing of it is cut off at 800 px, nor narrower, where it goes onto a second line.
            try:
                for width in (800, 700):
                    await app.cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 800, "deviceScaleFactor": 1, "mobile": False})
                    await app.wait_until(f"innerWidth === {width}")
                    seen = await app.eval(
                        f"(() => {{ const e = {shown}; const r = e.getBoundingClientRect();"
                        " const line = e.parentElement.getBoundingClientRect();"
                        " return {over: r.right - line.right, height: r.height}; })()"
                    )
                    assert seen["over"] <= 0.5, (width, seen)
                assert seen["height"] > 20, seen
            finally:
                await app.cdp.call("Emulation.clearDeviceMetricsOverride")
        finally:
            await app.eval("window.__undo()")
    run(scenario())


def test_no_statusline_segment_is_cut_off(app, run):
    async def scenario():
        await app.eval("""(() => {
          const ws = window.__bridge.actions.ws, call = ws.call;
          window.__undo = () => { ws.call = call; };
          ws.call = async (op, ...args) => {
            const result = await call.call(ws, op, ...args);
            const full = (labels) => ({source: "live", as_of: Date.now()/1000, windows: labels.map((label) => ({label, used_percent: 100, resets_at: null}))});
            if (op === "usage_summary") Object.assign(result.month_by_harness, {
              claude: {dollars: 1098.1, unknown_turns: 0, turns: 4, limits: full(["5h", "7d"])},
              opencode: {quota_dollars: 26.42, unknown_turns: 12, turns: 80, limits: full(["5h", "7d", "month"])},
              codex: {quota_dollars: 126.42, unknown_turns: 12, turns: 80, limits: full(["5h", "7d"])},
              vibe: {quota_dollars: 26.42, unknown_turns: 12, turns: 80, limits: full(["month"])}
            });
            return result;
          };
        })()""")
        try:
            await app.send("narrow", folder=app.paths.work)
            await app.wait_until("!!document.querySelector('.pane.focused .sl-month-vibe')")
            # A name with no place to break is wrapped too.
            seen = await app.eval("""(() => {
              const line = document.querySelector('.pane.focused .composer-statusline');
              const folder = line.querySelector('.sl-folder'), name = folder.textContent;
              line.style.width = '234px';
              folder.textContent = 'x'.repeat(80);
              const edge = line.getBoundingClientRect().right;
              const items = [...line.querySelectorAll('.sl-item')];
              const over = items.filter((e) => e.getBoundingClientRect().right > edge + 0.5).map((e) => e.className);
              // A divider stays behind its segment, never on a line of its own.
              const alone = [...line.querySelectorAll('.sl-sep')].filter((sep) => {
                const a = sep.previousElementSibling.getBoundingClientRect(), b = sep.getBoundingClientRect();
                return b.top >= a.bottom - 0.5;
              }).map((sep) => sep.previousElementSibling.className);
              const found = {items: items.length, over, alone, scroll: line.scrollWidth - line.clientWidth};
              line.style.width = '';
              folder.textContent = name;
              return found;
            })()""")
            assert seen["items"] > 8 and seen["over"] == [] and seen["alone"] == [] and seen["scroll"] <= 0, seen
        finally:
            await app.eval("window.__undo()")
    run(scenario())


def test_native_approval_header(app, run):
    async def scenario():
        sid, tid = await app.send("hi", folder=app.paths.work)
        await app.wait_turn_done(tid)
        pane = _pane(sid)
        selector = json.dumps(pane + ' [data-control="approval"]')
        await app.wait_until(f"!!document.querySelector({selector})")
        await app.eval(
            "(async () => { const {store, notify} = await import('./js/store.js');"
            "const log = store.logs.get(" + json.dumps(sid) + ");"
            "log.options = [{name:'mode', value:'native-auto', midsession:true,"
            "choices:[{value:'native-auto',label:'Native Auto'}]}]; notify(); })()"
        )
        await _says(app, pane + " .pane-approval-group", "Native approvals")
        assert await app.eval(f"!document.querySelector({selector})")
    run(scenario())


def test_remember_exact_permission(app, run):
    async def scenario():
        sid, first = await app.send("external", folder=app.paths.work)
        request = await app.wait_request(first)
        await app.click_text("Allow exact repeats this chat", within=_card(sid, request))
        assert await app.wait_turn_done(first) == "normal"
        same, second = await app.send("external")
        assert same == sid
        assert await app.wait_turn_done(second) == "normal"
        await _wait_chat(app, sid, "same request approved for this chat")

    run(scenario())
