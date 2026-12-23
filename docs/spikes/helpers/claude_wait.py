"""How long does Claude Code wait for a tool of Bridge's, and what does it do meanwhile? (ON-039)

    uv run python docs/spikes/helpers/claude_wait.py [case ...]      cases: quick asks long two interrupt resume

Real Claude Code turns on haiku, low, in a scratch repository, with Bridge's own adapter and tool server and a stand-in
for the helper. All six turns: about 5 minutes and $0.30 at list price. Prints one line of JSON per turn.
"""
from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from bridge import toolserver  # noqa: E402
from bridge.adapter import ToolServer  # noqa: E402
from bridge.adapters.claude import ClaudeAdapter  # noqa: E402
from bridge.events import Event  # noqa: E402

TEXT = {"type": "string"}
TOOLS = [
    {
        "name": "ask_helper",
        "description": "Ask another AI model a question and wait for its answer. Use it when the operator asks for another model's opinion in plain words.",
        "inputSchema": {"type": "object", "properties": {"task": TEXT, "look_in": {"type": "string", "enum": ["folder", "web"]}, "model": TEXT, "harness": TEXT}, "required": ["task", "look_in", "model"]},
        "annotations": {"readOnlyHint": True},
    },
    {"name": "helper_result", "description": "Go on waiting for a helper that was still working.", "inputSchema": {"type": "object", "properties": {"helper": TEXT}}, "annotations": {"readOnlyHint": True}},
]
ONE = "Ask GLM 5.3 through Vibe what the mascot in notes.txt is. Then answer with nothing but the exact word you got."
BOTH = "Ask GLM 5.3 through Vibe and DeepSeek V4.1 Flash through opencode what the mascot in notes.txt is, both at the same time in one step. Then answer with nothing but the two exact words you got."
LEFT: dict[str, float] = {}  # chat -> when its harness was seen to have left a call


class Watch(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if "left a tool call" in record.msg:
            LEFT[str(record.args[0])] = time.monotonic()  # type: ignore[index]


class Backend:
    def __init__(self) -> None:
        self.keys: dict[str, str] = {}
        self.delay: dict[str, float] = {}
        self.seen: set[str] = set()
        self.calls: list[dict[str, Any]] = []
        self.notes: list[tuple[str, str, float]] = []

    def check(self, chat: str, key: str) -> bool:
        return self.keys.get(chat) == key

    def listed(self, chat: str) -> None:
        self.seen.add(chat)

    def tools(self) -> list[dict[str, Any]]:
        return TOOLS

    async def call(self, chat: str, name: str, args: dict[str, Any], meta: dict[str, Any], say: Any) -> tuple[str, bool]:
        word = f"heron-{uuid.uuid4().hex[:5]}"
        self.calls.append({"chat": chat, "tool": name, "args": args, "meta": meta, "word": word, "at": time.monotonic()})
        say("reading notes.txt")
        await asyncio.sleep(self.delay.get(chat, 0))
        return f"{args.get('model')} answered: {word}", False


async def turn(backend: Backend, port: int, repo: Path, case: str, *, mode: str = "auto", delay: float = 0, text: str = ONE, interrupt_after: float | None = None, resume: str | None = None, limit: float = 90) -> str:
    chat = f"{case}-{uuid.uuid4().hex[:6]}"
    backend.keys[chat], backend.delay[chat] = uuid.uuid4().hex, delay
    events: list[Event] = []
    done = asyncio.Event()

    async def emit(ev: Event) -> None:
        events.append(ev)
        if ev.kind == "request_opened":
            asyncio.get_running_loop().create_task(session.answer(ev.data["request_id"], {"allow": True, "note": None}))
        if ev.kind == "turn_done":
            done.set()

    server = ToolServer(f"http://127.0.0.1:{port}/tools/{chat}", backend.keys[chat], ("ask_helper", "helper_result"), lambda: chat in backend.seen)
    session = await ClaudeAdapter().open(repo, {"model": "haiku", "effort": "low", "mode": mode}, resume, emit, tool_server=server)
    out: dict[str, Any] = {"case": case, "mode": mode, "delay": delay}
    try:
        start = time.monotonic()
        await session.send([{"type": "text", "text": text}], "turn-1")
        if interrupt_after is not None:
            while not [c for c in backend.calls if c["chat"] == chat]:
                await asyncio.sleep(0.05)
            await asyncio.sleep(interrupt_after)
            pressed = time.monotonic()
            await session.interrupt()
        try:
            await asyncio.wait_for(done.wait(), limit)
        except TimeoutError:
            out["gave_up_waiting_for_the_turn"] = limit
        out["seconds"] = round(time.monotonic() - start, 1)
        if interrupt_after is not None:
            await asyncio.sleep(3)
            out["left_after_interrupt"] = round(LEFT[chat] - pressed, 1) if chat in LEFT else None
        calls = [c for c in backend.calls if c["chat"] == chat]
        said = "".join(ev.data.get("text", "") for ev in events if ev.kind == "text")
        out |= {
            "calls": [{"tool": c["tool"], "args": c["args"], "meta": c["meta"], "after": round(c["at"] - start, 1)} for c in calls],
            "words_that_arrived": [c["word"] in said for c in calls],
            "cards": [ev.data.get("tool", {}).get("name") for ev in events if ev.kind == "request_opened"],
            "steps": [[ev.data["name"], ev.data["title"]] for ev in events if ev.kind == "tool_started"],
            "results": [[ev.data.get("status"), str(ev.data.get("output"))[:200]] for ev in events if ev.kind == "tool_updated"],
            "ended": [ev.data.get("ended") for ev in events if ev.kind == "turn_done"],
            "errors": [ev.data.get("message") for ev in events if ev.kind == "error"],
            "dollars": [ev.data.get("dollars") for ev in events if ev.kind == "usage"],
            "servers": [{k: v for k, v in s.items() if k in ("name", "status", "scope")} | {"url": (s.get("config") or {}).get("url")} for s in (await session._client.get_mcp_status())["mcpServers"] if s["name"] == "bridge"],
            "requests": [[m, round(at - start, 1)] for c, m, at in backend.notes if c == chat],
            "said": said[-200:],
        }
    finally:
        await session.close()
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return session.harness_session_id


async def main(cases: set[str]) -> None:
    logging.getLogger("bridge.toolserver").setLevel(logging.INFO)
    logging.getLogger("bridge.toolserver").addHandler(Watch())
    toolserver.PROGRESS_SECONDS = 1.0 if "interrupt" in cases and len(cases) == 1 else 10.0
    backend = Backend()
    read = toolserver._read_body

    async def recording(request: web.Request) -> bytes | None:
        data = await read(request)
        backend.notes.append((request.match_info["chat"], str(json.loads(data or b"{}").get("method")), time.monotonic()))
        return data

    toolserver._read_body = recording  # type: ignore[assignment]
    app = web.Application()
    toolserver.add_tool_routes(app, backend)
    runner = web.AppRunner(app, shutdown_timeout=1)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = int(site._server.sockets[0].getsockname()[1])  # type: ignore[union-attr]
    with tempfile.TemporaryDirectory(prefix="bridge-claude-wait-", ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "notes.txt").write_text("The mascot is a heron.\n", encoding="utf-8")

        async def quick_and_resume() -> None:
            sid = await turn(backend, port, repo, "quick")
            if "resume" in cases:
                await turn(backend, port, repo, "resume", resume=sid)

        jobs = []
        if {"quick", "resume"} & cases:
            jobs.append(quick_and_resume())
        if "asks" in cases:
            jobs.append(turn(backend, port, repo, "asks", mode="default"))
        if "long" in cases:
            jobs.append(turn(backend, port, repo, "long", delay=290, limit=400))
        if "two" in cases:
            jobs.append(turn(backend, port, repo, "two", delay=20, text=BOTH))
        if "interrupt" in cases:
            jobs.append(turn(backend, port, repo, "interrupt", delay=40, interrupt_after=5))
        for result in await asyncio.gather(*jobs, return_exceptions=True):
            if isinstance(result, BaseException):
                print(json.dumps({"failed": repr(result)}), flush=True)
    await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main(set(sys.argv[1:]) or {"quick", "asks", "long", "two", "interrupt", "resume"}))
