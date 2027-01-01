from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import aiohttp

from bridge.about_tools import About
from bridge.adapter import AdapterError, Capabilities, Emit, SessionInfo, ToolServer
from bridge.events import Event

_DEFAULT_COMMANDS: list[dict[str, str]] = [
    {"name": "clear", "description": "Clear conversation history", "hint": ""},
    {"name": "compact", "description": "Compact conversation context", "hint": "[focus]"},
    {"name": "context", "description": "Show context window usage", "hint": ""},
    {"name": "model", "description": "Switch model mid-session", "hint": "<name>"},
    {"name": "help", "description": "Show available fake prompts", "hint": ""},
]

_OPTION_SPECS: list[tuple[str, str, str, list[tuple[str, str]], bool]] = [
    (
        "model",
        "Model",
        "fake-1",
        [("fake-1", "fake-1"), ("fake-2", "fake-2")],
        True,
    ),
    (
        "effort",
        "Effort",
        "medium",
        [("low", "Low"), ("medium", "Medium"), ("high", "High")],
        True,
    ),
    (
        "mode",
        "Mode",
        "auto",
        [
            ("default", "Default"),
            ("acceptEdits", "Accept edits"),
            ("auto", "Auto"),
            ("plan", "Plan"),
        ],
        True,
    ),
]


# "work fake-1: <task>", its second line the check, or "use fake-1 here" for the whole chat. "+ fake-2" after the name has that one review it.
_HANDS_OVER = re.compile(r"(work|use) (fake-\d)(?: \+ (fake-\d))?(?: here|: (.*))\Z", re.S)


def _first_text(blocks: list[dict[str, Any]]) -> str:
    """What it was told, without what Bridge put in front."""
    texts = [str(block.get("text", "")) for block in blocks if block.get("type") == "text"]
    return next((text for text in texts if not text.startswith("[Bridge]")), texts[0] if texts else "")


class FakeAdapterSession:
    def __init__(
        self,
        folder: Path,
        options: dict[str, str],
        resume_id: str | None,
        emit: Emit,
        script: dict[str, list[Event | Callable[..., Any]]] | None,
        tool_server: ToolServer | None = None,
    ) -> None:
        self._tool_server = tool_server
        self.folder = folder
        self.harness_session_id = resume_id or f"fake-{uuid.uuid4().hex[:8]}"
        self.opened_options: dict[str, str] = dict(options)
        self.resume_id: str | None = resume_id
        self._emit = emit
        self._script = script or {}
        self._check = ""  # the command a helper at work was last told to run
        self._options: dict[str, str] = {
            name: options.get(name, default)
            for name, _label, default, _choices, _mid in _OPTION_SPECS
        }
        if self._options.get("mode") == "accept-edits":
            self._options["mode"] = "acceptEdits"
        self._dead = False
        self._closed = False
        self._turn_queue: asyncio.Queue[
            tuple[list[dict[str, Any]], str, asyncio.Event] | None
        ] = asyncio.Queue()
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._current_interrupt: asyncio.Event | None = None
        self._interrupted = asyncio.Event()
        self._worker = asyncio.create_task(self._run_loop())

    def _check_alive(self) -> None:
        if self._dead or self._closed:
            raise AdapterError("Fake adapter session is no longer running")

    def _options_event(self) -> Event:
        items = []
        for name, label, _default, choices, midsession in _OPTION_SPECS:
            items.append(
                {
                    "name": name,
                    "label": label,
                    "value": self._options[name],
                    "choices": [{"value": v, "label": lbl} for v, lbl in choices],
                    "midsession": midsession,
                }
            )
        return Event("options", {"options": items})

    def _usage_event(self, turn_id: str) -> Event:
        return Event(
            "usage",
            {
                "model": self._options["model"],
                "input": 120,
                "output": 45,
                "cache_read": 0,
                "cache_write": 0,
                "thinking": 0,
                "dollars": 0.0005,
                "dollars_source": "reported",
            },
            turn_id=turn_id,
        )

    async def _emit_initial(self) -> None:
        await self._emit(self._options_event())
        await self._emit(Event("commands", {"commands": list(_DEFAULT_COMMANDS)}))

    async def send(self, blocks: list[dict[str, Any]], turn_id: str) -> None:
        self._check_alive()
        turn_interrupt = asyncio.Event()
        self._current_interrupt = turn_interrupt
        self._turn_queue.put_nowait((blocks, turn_id, turn_interrupt))

    async def answer(self, request_id: str, answer: dict[str, Any]) -> None:
        self._check_alive()
        fut = self._pending.pop(request_id, None)
        if fut is not None and not fut.done():
            fut.set_result(answer)

    async def interrupt(self) -> None:
        self._check_alive()
        self._interrupted.set()
        if self._current_interrupt is not None:
            self._current_interrupt.set()
        for req_id in list(self._pending):
            fut = self._pending.pop(req_id, None)
            if fut is not None and not fut.done():
                fut.cancel()

    async def set_option(self, name: str, value: str) -> None:
        self._check_alive()
        if name not in self._options:
            raise AdapterError(f"Unknown option: {name}")
        self._options[name] = value
        await self._emit(self._options_event())

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._interrupted.set()
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.cancel()
        self._pending.clear()
        self._turn_queue.put_nowait(None)
        if not self._worker.done():
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass

    async def _ask_and_wait(
        self, turn_id: str, data: dict[str, Any]
    ) -> dict[str, Any] | None:
        req_id = data["request_id"]
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut
        await self._emit(Event("request_opened", data, turn_id=turn_id))
        try:
            return await fut
        except asyncio.CancelledError:
            self._pending.pop(req_id, None)
            if self._closed:
                raise
            return None

    async def _run_loop(self) -> None:
        try:
            while True:
                item = await self._turn_queue.get()
                if item is None:
                    break
                blocks, turn_id, turn_interrupt = item
                self._interrupted = turn_interrupt
                await self._execute_turn(blocks, turn_id)
                if self._dead:
                    break
        except asyncio.CancelledError:
            return

    async def _execute_turn(self, blocks: list[dict[str, Any]], turn_id: str) -> None:
        text = _first_text(blocks)
        if text in self._script:
            await self._run_script(self._script[text], turn_id)
            return

        if self.opened_options.get("helper") == "work":
            await self._run_work(text, turn_id)
        elif self.opened_options.get("helper") == "folder" and text.startswith("Review a piece of work"):
            await self._run_review(text, turn_id)
        elif self._tool_server is not None and (text.startswith(("ask fake", "helper ")) or _HANDS_OVER.match(text)):
            await self._run_ask(self._tool_server, text, turn_id)
        elif self._tool_server is not None and text.startswith("tool "):
            await self._run_tool(self._tool_server, text, turn_id)
        elif text == "external":
            await self._run_perm(turn_id, outside_sandbox=False, command="cat ../report", tool_name="bash", external=True)
        elif text == "perm":
            await self._run_perm(turn_id, outside_sandbox=False, command="git push origin main", tool_name="Bash")
        elif text == "sandbox":
            await self._run_perm(turn_id, outside_sandbox=True, command="git tag v1", tool_name="run_command")
        elif text == "question":
            await self._run_question(turn_id)
        elif text == "plan":
            await self._run_plan(turn_id)
        elif text == "edit":
            await self._run_edit(turn_id)
        elif text == "long":
            await self._run_long(turn_id)
        elif text.startswith("background"):
            await self._run_background(turn_id, done=text == "background done")
        elif text == "crash":
            await self._run_crash(turn_id)
        elif text == "limit":
            await self._run_limit(turn_id)
        elif text == "unknown":
            await self._run_unknown(turn_id)
        elif text == "msgq":
            await self._run_msgq(turn_id)
        elif text == "msgplan":
            await self._run_msgq(turn_id, plan=True)
        elif text == "withdraw":
            await self._run_withdraw(turn_id)
        elif text == "/clear":
            await self._emit(Event("history_cleared", {"how": "clear"}, turn_id=turn_id))
            await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))
        else:
            msg_id = f"m-{uuid.uuid4().hex[:8]}"
            await self._emit(
                Event("text", {"text": f"echo: {text}", "message_id": msg_id}, turn_id=turn_id)
            )
            await self._emit(self._usage_event(turn_id))
            await self._emit(Event("context", {"used": 12400, "size": 200000}, turn_id=turn_id))
            await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_ask(self, server: ToolServer, text: str, turn_id: str) -> None:
        """Ask another fake chat, as Claude would (ON-039): "ask fake-1: <task>", or "helper <task>", which needs a card. Or hand work over: `_HANDS_OVER`."""
        words = text.split(None, 1 if text.startswith("helper") else 2)
        name, title, args = "ask_helper", "Ask fake-1", {"task": words[-1], "look_in": "web" if "research" in text else "folder", "model": "fake-1"}
        over = _HANDS_OVER.match(text)
        if over:
            verb, model, reviewer, rest = over.groups(default="")
            task, _, check = rest.partition("\n")
            args = {"model": model, "reviewer": reviewer} | ({"task": task, "check": check} if verb == "work" else {})
            name, title = ("give_work", f"Give work to {model}") if verb == "work" else ("use_for_this_chat", f"Let {model} do the coding work")
        tool_id = f"tool-{uuid.uuid4().hex[:8]}"
        await self._emit(Event("tool_started", {"tool_id": tool_id, "name": "Helper", "title": title, "shape": "other", "input": args}, turn_id=turn_id))
        call = asyncio.create_task(self._call_tool(server, name, args, tool_id))
        stop = asyncio.create_task(self._interrupted.wait())
        try:
            await asyncio.wait({call, stop}, return_when=asyncio.FIRST_COMPLETED)
            answer = call.result() if call.done() else None
        finally:
            call.cancel()
            stop.cancel()
        done = {"status": "done", "output": answer} if answer is not None else {"status": "failed", "output": "Interrupted"}
        await self._emit(Event("tool_updated", {"tool_id": tool_id, **done}, turn_id=turn_id))
        if answer is not None:
            await self._emit(Event("text", {"text": "The helper has answered.", "message_id": f"m-{uuid.uuid4().hex[:8]}"}, turn_id=turn_id))
            await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal" if answer is not None else "interrupted"}, turn_id=turn_id))

    async def _run_tool(self, server: ToolServer, text: str, turn_id: str) -> None:
        """One of Bridge's own tools, as a model would call it (ON-047): "tool <name> <json>"."""
        _tool, name, *given = text.split(None, 2)
        args, tool_id = json.loads(given[0]) if given else {}, f"tool-{uuid.uuid4().hex[:8]}"
        await self._emit(Event("tool_started", {"tool_id": tool_id, "name": f"mcp__bridge__{name}", "title": name, "shape": "other", "input": args}, turn_id=turn_id))
        answer = await self._call_tool(server, name, args, tool_id)
        await self._emit(Event("tool_updated", {"tool_id": tool_id, "status": "done", "output": answer}, turn_id=turn_id))
        await self._emit(Event("text", {"text": answer, "message_id": f"m-{uuid.uuid4().hex[:8]}"}, turn_id=turn_id))
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_work(self, text: str, turn_id: str) -> None:
        """A helper at work (ON-039): it adds a line to `worked.txt`, runs what stands in backticks in its brief, and then the check it is told to run.

        How each check ends is taken from the script's "exits", or it passes. "slowly" in the brief: it waits until `release` is set, or somebody stops it,
        or as long as "for 3 s" says. "30 lines" makes it write so many, and "only tests" puts them into a test.
        """
        told = re.search(r"1200000 milliseconds[^\n]*:\n\n(.+)\Z", text, re.S)
        self._check = told[1] if told else self._check
        brief = text.split("\n\nWhen the work is done", 1)[0]
        first = brief.partition("\n")[0]
        if not text.startswith("Now run exactly"):
            path, tool_id = self.folder / ("tests/test_worked.txt" if "only tests" in brief else "worked.txt"), f"tool-{uuid.uuid4().hex[:8]}"
            asked = re.search(r"(\d+) lines", first)
            written = "".join(f"{n}: {first}\n" for n in range(1, int(asked[1]) + 1)) if asked else f"{first}\n"
            await self._emit(Event("tool_started", {"tool_id": tool_id, "name": "edit", "title": "edit", "shape": "edit", "input": {"filePath": str(path)}}, turn_id=turn_id))
            path.parent.mkdir(exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as file:
                file.write(written)
            await self._emit(Event("tool_updated", {"tool_id": tool_id, "status": "done", "diff": {"path": str(path), "old_text": "", "new_text": written}}, turn_id=turn_id))
        if "slowly" in brief:
            await self._wait_for_release(brief)
        exits = (self._script or {}).get("exits") or []
        for command in [*re.findall(r"`([^`]+)`", brief), *([self._check] if self._check else [])]:
            if self._interrupted.is_set():
                break
            await self._run_command(turn_id, command, exits.pop(0) if exits and command == self._check else 0)
        if self._interrupted.is_set():
            await self._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id))
            return
        await self._emit(Event("text", {"text": f"Done: {first}", "message_id": f"m-{uuid.uuid4().hex[:8]}"}, turn_id=turn_id))
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _wait_for_release(self, brief: str) -> None:
        self.release = asyncio.Event()
        waits = [asyncio.create_task(e.wait()) for e in (self.release, self._interrupted)]
        seconds = re.search(r"for (\d+) s\b", brief)
        await asyncio.wait(waits, timeout=int(seconds[1]) if seconds else None, return_when=asyncio.FIRST_COMPLETED)
        for wait in waits:
            wait.cancel()

    async def _run_review(self, text: str, turn_id: str) -> None:
        """A helper that reads what another one changed (ON-039). In the brief: "The review waits", also "for 2 s", "The review fails." or "The review is empty."."""
        step = {"tool_id": f"tool-{uuid.uuid4().hex[:8]}", "name": "read", "title": "read", "shape": "read", "input": {"filePath": str(self.folder / "worked.txt")}}
        await self._emit(Event("tool_started", step, turn_id=turn_id))
        if "The review waits" in text:
            await self._wait_for_release(text)
        await self._emit(Event("tool_updated", {"tool_id": step["tool_id"], "status": "done"}, turn_id=turn_id))
        ended = "interrupted" if self._interrupted.is_set() else "failed" if "The review fails." in text else "normal"
        if ended == "failed":
            await self._emit(Event("error", {"message": "Your plan is used up."}, turn_id=turn_id))
        elif ended == "normal" and "The review is empty." not in text:
            await self._emit(Event("text", {"text": "1. worked.txt, line 1: it does not say when.", "message_id": f"m-{uuid.uuid4().hex[:8]}"}, turn_id=turn_id))
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": ended}, turn_id=turn_id))

    async def _run_command(self, turn_id: str, command: str, exit_code: int) -> None:
        """A command as opencode runs it: the step begins, asks, and says how it ended."""
        tool_id = f"tool-{uuid.uuid4().hex[:8]}"
        tool = {"name": "bash", "shape": "command", "command": command, "raw": {"command": command}}
        await self._emit(Event("tool_started", {"tool_id": tool_id, "name": "bash", "title": "bash", "shape": "command", "input": {"command": command}}, turn_id=turn_id))
        answer = await self._ask_and_wait(turn_id, {"request_id": tool_id, "kind": "permission", "answer_by": "request", "tool": tool, "outside_sandbox": False})
        ended = {"status": "done", "output": f"exit code {exit_code}", "exit": exit_code} if answer and answer.get("allow") else {"status": "failed", "output": "The user rejected permission to use this specific tool call."}
        await self._emit(Event("tool_updated", {"tool_id": tool_id, **ended}, turn_id=turn_id))

    @staticmethod
    async def _call_tool(server: ToolServer, name: str, args: dict[str, Any], tool_id: str) -> str:
        params = {"name": name, "arguments": args, "_meta": {"claudecode/toolUseId": tool_id}}
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
        reply: dict[str, Any] = {}
        async with aiohttp.ClientSession() as http:
            async with http.post(server.url, json=body, headers={"Authorization": f"Bearer {server.key}"}) as resp:
                async for line in resp.content:
                    if line.startswith(b"data: "):
                        reply = json.loads(line[len(b"data: ") :])
        return str(reply["result"]["content"][0]["text"])

    async def _run_script(
        self, items: list[Event | Callable[..., Any]], turn_id: str
    ) -> None:
        for entry in items:
            if isinstance(entry, Event):
                ev = entry if entry.turn_id is not None else replace(entry, turn_id=turn_id)
                await self._emit(ev)
            elif callable(entry):
                sig = inspect.signature(entry)
                argc = len(sig.parameters)
                if argc == 0:
                    res = entry()
                elif argc == 1:
                    res = entry(turn_id)
                else:
                    res = entry(self, turn_id)
                if inspect.isawaitable(res):
                    res = await res
                if isinstance(res, Event):
                    ev = res if res.turn_id is not None else replace(res, turn_id=turn_id)
                    await self._emit(ev)
                elif isinstance(res, list):
                    for sub in res:
                        if isinstance(sub, Event):
                            ev = sub if sub.turn_id is not None else replace(sub, turn_id=turn_id)
                            await self._emit(ev)

    async def _run_perm(
        self, turn_id: str, *, outside_sandbox: bool, command: str, tool_name: str, external: bool = False
    ) -> None:
        req_id = f"req-{uuid.uuid4().hex[:8]}"
        raw = (
            {"CommandLine": command, "BypassSandbox": outside_sandbox}
            if tool_name == "run_command"
            else {"command": command}
        )
        ans = await self._ask_and_wait(
            turn_id,
            {
                "request_id": req_id,
                **({"remember_exact": True, "reason": "Access outside the project folder"} if external else {}),
                "kind": "permission",
                "answer_by": "request",
                "tool": {
                    "name": tool_name,
                    "shape": "command",
                    "command": command,
                    "raw": raw,
                },
                "outside_sandbox": outside_sandbox,
            },
        )
        if ans is None or self._interrupted.is_set():
            await self._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id))
            return
        msg_id = f"m-{uuid.uuid4().hex[:8]}"
        if ans.get("allow"):
            reply = f"Ran `{command}` successfully."
        else:
            note = ans.get("note")
            reply = f"Denied `{command}`" + (f" ({note})." if note else ".")
        await self._emit(Event("text", {"text": reply, "message_id": msg_id}, turn_id=turn_id))
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_question(self, turn_id: str) -> None:
        req_id = f"req-{uuid.uuid4().hex[:8]}"
        ans = await self._ask_and_wait(
            turn_id,
            {
                "request_id": req_id,
                "kind": "question",
                "answer_by": "request",
                "questions": [
                    {
                        "question": "Which branch should receive the change?",
                        "header": "Target",
                        "options": [
                            {"label": "main", "description": "Apply directly to main"},
                            {"label": "fix/branch", "description": "Create a new branch"},
                        ],
                        "multi": False,
                    }
                ],
                "outside_sandbox": False,
            },
        )
        if ans is None or self._interrupted.is_set():
            await self._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id))
            return
        msg_id = f"m-{uuid.uuid4().hex[:8]}"
        await self._emit(
            Event(
                "text",
                {"text": f"Received answers: {ans.get('answers', {})}", "message_id": msg_id},
                turn_id=turn_id,
            )
        )
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_plan(self, turn_id: str) -> None:
        req_id = f"req-{uuid.uuid4().hex[:8]}"
        ans = await self._ask_and_wait(
            turn_id,
            {
                "request_id": req_id,
                "kind": "plan",
                "answer_by": "request",
                "plan": "## Plan\n1. Inspect affected files\n2. Apply fix\n3. Run test suite",
                "outside_sandbox": False,
            },
        )
        if ans is None or self._interrupted.is_set():
            await self._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id))
            return
        msg_id = f"m-{uuid.uuid4().hex[:8]}"
        reply = "Plan approved; proceeding." if ans.get("approve") else f"Plan rejected: {ans.get('note') or ''}".strip()
        await self._emit(Event("text", {"text": reply, "message_id": msg_id}, turn_id=turn_id))
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_edit(self, turn_id: str) -> None:
        tool_id = f"tool-{uuid.uuid4().hex[:8]}"
        await self._emit(
            Event(
                "tool_started",
                {
                    "tool_id": tool_id,
                    "name": "Edit",
                    "title": "Edit sample.py",
                    "shape": "edit",
                    "input": {"path": "sample.py"},
                },
                turn_id=turn_id,
            )
        )
        await self._emit(
            Event(
                "tool_updated",
                {
                    "tool_id": tool_id,
                    "status": "done",
                    "diff": {
                        "path": "sample.py",
                        "old_text": "def value():\n    return 1\n",
                        "new_text": "def value():\n    return 2\n",
                        "hunks": [
                            {
                                "oldStart": 1,
                                "oldLines": 2,
                                "newStart": 1,
                                "newLines": 2,
                                "lines": [" def value():", "-    return 1", "+    return 2"],
                            }
                        ],
                    },
                },
                turn_id=turn_id,
            )
        )
        msg_id = f"m-{uuid.uuid4().hex[:8]}"
        await self._emit(
            Event("text", {"text": "Updated `sample.py`.", "message_id": msg_id}, turn_id=turn_id)
        )
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_background(self, turn_id: str, *, done: bool) -> None:
        """A command that goes on after the turn, until "background done"."""
        task = {"task_id": "b1", "tool_id": "bg-1", "what": "command"}
        if done:
            await self._emit(Event("task_ended", {**task, "status": "completed", "summary": "done", "report": "", "output_file": ""}, turn_id=turn_id))
        else:
            await self._emit(Event("task_started", {**task, "description": "Run the tests", "background": True, "command": "pytest -q"}, turn_id=turn_id))
        await self._emit(Event("text", {"text": "It has ended." if done else "It runs in the background.", "message_id": f"m-{turn_id}"}, turn_id=turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_long(self, turn_id: str) -> None:
        msg_id = f"m-{uuid.uuid4().hex[:8]}"
        for i in range(40):
            if self._interrupted.is_set():
                await self._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id))
                return
            await self._emit(
                Event("text", {"text": f"chunk {i + 1} ", "message_id": msg_id}, turn_id=turn_id)
            )
            try:
                await asyncio.wait_for(self._interrupted.wait(), timeout=0.05)
                await self._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id))
                return
            except asyncio.TimeoutError:
                pass
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_crash(self, turn_id: str) -> None:
        self._dead = True
        await self._emit(
            Event("error", {"message": "Fake harness process exited unexpectedly"}, turn_id=turn_id)
        )
        await self._emit(Event("turn_done", {"ended": "failed"}, turn_id=turn_id))

    async def _run_limit(self, turn_id: str) -> None:
        """A used-up Claude plan limit, as Claude Code tells it, put through Claude's own mapping."""
        from bridge.adapters.claude_map import MapState, map_message  # it loads Claude's SDK

        said = "You've hit your 5-hour limit · out of usage credits"
        info = {"status": "rejected", "resetsAt": int(time.time()) + 3600, "rateLimitType": "five_hour", "isUsingOverage": False}
        reply = {"id": f"m-{uuid.uuid4().hex[:8]}", "model": "<synthetic>", "content": [{"type": "text", "text": said}]}
        state = MapState()
        for wire in (
            {"type": "rate_limit_event", "rate_limit_info": info},
            {"type": "assistant", "message": reply, "error": "rate_limit"},
            {"type": "result", "subtype": "success", "is_error": True, "result": said},
        ):
            for event in map_message(wire, turn_id, state):
                if event.kind != "usage":  # nothing was used
                    await self._emit(event)

    async def _run_unknown(self, turn_id: str) -> None:
        await self._emit(
            Event(
                "error",
                {
                    "message": "Unrecognised harness message",
                    "raw": {"type": "mystery_frame", "value": 42},
                },
                turn_id=turn_id,
            )
        )
        msg_id = f"m-{uuid.uuid4().hex[:8]}"
        await self._emit(
            Event("text", {"text": "Recovered after unknown frame.", "message_id": msg_id}, turn_id=turn_id)
        )
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_msgq(self, turn_id: str, *, plan: bool = False) -> None:
        """A question that is taken as a message; with `plan`, a plan beside it that is too."""
        if plan:
            data = {"request_id": f"req-{uuid.uuid4().hex[:8]}", "kind": "plan", "answer_by": "message", "plan": "## Plan\n1. Do it", "outside_sandbox": False}
            await self._emit(Event("request_opened", data, turn_id=turn_id))
        req_id = f"req-{uuid.uuid4().hex[:8]}"
        await self._emit(
            Event(
                "request_opened",
                {
                    "request_id": req_id,
                    "kind": "question",
                    "answer_by": "message",
                    "questions": [
                        {
                            "question": "Continue with deployment?",
                            "options": [
                                {"label": "Yes", "description": "Proceed"},
                                {"label": "No", "description": "Stop here"},
                            ],
                            "multi": False,
                        }
                    ],
                    "outside_sandbox": False,
                },
                turn_id=turn_id,
            )
        )
        await self._emit(self._usage_event(turn_id))
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))

    async def _run_withdraw(self, turn_id: str) -> None:
        req_id = f"req-{uuid.uuid4().hex[:8]}"
        await self._emit(
            Event(
                "request_opened",
                {
                    "request_id": req_id,
                    "kind": "permission",
                    "answer_by": "request",
                    "tool": {
                        "name": "Bash",
                        "shape": "command",
                        "command": "git push origin main",
                        "raw": {"command": "git push origin main"},
                    },
                    "outside_sandbox": False,
                },
                turn_id=turn_id,
            )
        )
        await asyncio.sleep(0.02)
        await self._emit(
            Event(
                "request_closed",
                {"request_id": req_id, "outcome": "lost", "by": "auto"},
                turn_id=turn_id,
            )
        )
        await self._emit(Event("turn_done", {"ended": "normal"}, turn_id=turn_id))


class FakeAdapter:
    def __init__(
        self,
        script: dict[str, list[Event | Callable[..., Any]]] | None = None,
        *,
        name: str = "fake",
        images: bool = True,
        deny_note: bool = True,
        app_rules: bool = True,
        plain_only: bool = False,
        helper_kinds: frozenset[str] = frozenset(),
        asks_helpers: bool = False,
    ) -> None:
        self.name = name
        if name == "fake":  # under another tool's id it stands for that tool, and is described as that one
            self.about = About("Fake adapter", "FA", None, "dollars", "Dollars", "auto", ({"mode": "auto"}, {"mode": "default"}))
        self._script = script
        self._caps = Capabilities(
            images=images, deny_note=deny_note, app_rules=app_rules, plain_only=plain_only, helper_kinds=helper_kinds, asks_helpers=asks_helpers
        )
        self.opened: list[FakeAdapterSession] = []

    def capabilities(self) -> Capabilities:
        return self._caps

    def ready(self) -> tuple[str, str | None]:
        return "ready", None

    async def list_sessions(self, folder: Path) -> list[SessionInfo]:
        return []

    async def open(
        self,
        folder: Path,
        options: dict[str, str],
        resume_id: str | None,
        emit: Emit,
        *,
        tool_server: ToolServer | None = None,
    ) -> FakeAdapterSession:
        session = FakeAdapterSession(folder, options, resume_id, emit, self._script, tool_server)
        self.opened.append(session)
        await session._emit_initial()
        return session
