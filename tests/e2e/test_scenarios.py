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

import pytest

pytestmark = pytest.mark.e2e

# Read from bridge/gui/js: composer.js (statusline, textarea), header.js
# (draft harness select, working pill), sessions.js (sidebar state badge),
# cards.js (request cards), panes.js (the pane's data-session).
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
