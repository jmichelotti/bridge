"""``python -m bridge.testkit look``: one look at the real Bridge window (ON-025).

Launches a sandboxed Bridge (fake adapter, off-screen by default), optionally
sends one message, then writes a screenshot, the page text and the page's
logged errors to a folder and prints one JSON object naming them.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from bridge.testkit import _page
from bridge.testkit.sandbox import Sandbox, SandboxError

REAL_WARNING = (
    "look --real starts a real harness; a harness turn needs the operator's yes (AGENTS.md)."
)
_REAL_TURN_TIMEOUT = 120.0
_FAKE_TURN_TIMEOUT = 30.0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m bridge.testkit")
    sub = parser.add_subparsers(dest="command", required=True)
    look = sub.add_parser("look", help="launch a sandboxed Bridge and capture it")
    look.add_argument("--real", action="store_true", help="use a real harness (Claude), not the fake")
    look.add_argument("--folder", action="append", default=[], metavar="P",
                      help="folder to pin and use for --send (repeatable)")
    look.add_argument("--send", default=None, metavar="TEXT", help="send TEXT into a new session")
    look.add_argument("--out", default=None, metavar="DIR", help="where to write the files")
    look.add_argument("--on-screen", action="store_true", help="show the window (for a human)")
    return parser


async def _choose_harness(app, harness: str) -> None:
    """Pick ``harness`` in the focused draft and prove the draft took it."""
    pane = await app.eval(_page.FOCUSED_PANE)
    if not isinstance(pane, dict) or "index" not in pane:
        raise SandboxError("no focused pane to choose a harness in")
    index = int(pane["index"])
    if await app.eval(_page.choose_harness(index, harness)) is not True:
        raise SandboxError(f"the draft has no harness choice for {harness!r}")
    try:
        await app.wait_until(
            f"window.__bridge.store.panes[{index}].draft.harness === {_page.js_str(harness)}",
            timeout=5.0,
        )
    except SandboxError as exc:
        raise SandboxError(f"the draft did not switch to harness {harness!r}: {exc}") from None


async def _look(args: argparse.Namespace, out: Path) -> dict:
    folders = [Path(f) for f in args.folder]
    async with Sandbox.launch(
        fake=not args.real,
        offscreen=not args.on_screen,
        folders=folders,
        allow_outside=bool(folders),
    ) as app:
        turn = None
        if args.send is not None:
            if args.real:
                # A real draft picks the first available harness; ask for Claude.
                await _choose_harness(app, "claude")
                # send re-checks the draft right before it submits.
                app.expect_harness = "claude"
            target = folders[0] if folders else app.paths.work
            wait = _REAL_TURN_TIMEOUT if args.real else _FAKE_TURN_TIMEOUT
            # A real harness can take well over send's default 10 s to create
            # its session before Bridge records the user message.
            session, turn_id = await app.send(args.send, folder=target, timeout=wait)
            ended = await app.wait_turn_done(turn_id, timeout=wait)
            turn = {"session": session, "turn_id": turn_id, "ended": ended}
        out.mkdir(parents=True, exist_ok=True)
        screen = await app.screenshot(out / "screen.png")
        text = out / "text.txt"
        text.write_text(await app.text(), encoding="utf-8")
        errors = out / "errors.json"
        errors.write_text(json.dumps(app.errors(), indent=2), encoding="utf-8")
    return {"screen": str(screen), "text": str(text), "errors": str(errors), "turn": turn}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.real:
        print(REAL_WARNING, file=sys.stderr)
    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="bridge-look-"))
    try:
        result = asyncio.run(_look(args, out))
    except SandboxError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
