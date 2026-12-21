"""Task 9 Step 1 gated probe: capture raw Claude Code SDK messages as test fixtures.

DO NOT run without explicit operator approval — spends Claude haiku tokens.

Usage:
    uv run python tools/claude_probe.py <scratch_repo> [fixtures_dir]
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import claude_agent_sdk
from claude_agent_sdk import (
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    PermissionResultAllow,
    ToolPermissionContext,
)


def _scrub_env() -> None:
    for key in list(os.environ):
        if key.upper().startswith("CLAUDE") or key.upper() == "ANTHROPIC_API_KEY":
            os.environ.pop(key, None)


def _claude_version(cli_path: str) -> str:
    try:
        proc = subprocess.run(
            [cli_path, "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return (proc.stdout or proc.stderr).strip()
    except Exception as exc:
        return f"error: {exc}"


def _serialize_context(ctx: ToolPermissionContext) -> dict[str, Any]:
    suggestions = []
    for item in getattr(ctx, "suggestions", None) or []:
        if hasattr(item, "to_dict"):
            try:
                suggestions.append(item.to_dict())
            except Exception:
                suggestions.append(repr(item))
        else:
            suggestions.append(item)
    return {
        "tool_use_id": getattr(ctx, "tool_use_id", None),
        "agent_id": getattr(ctx, "agent_id", None),
        "blocked_path": getattr(ctx, "blocked_path", None),
        "decision_reason": getattr(ctx, "decision_reason", None),
        "title": getattr(ctx, "title", None),
        "display_name": getattr(ctx, "display_name", None),
        "description": getattr(ctx, "description", None),
        "suggestions": suggestions,
    }


def _redact_server_info(info: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(info, dict):
        return info
    cleaned = dict(info)
    if isinstance(cleaned.get("account"), dict):
        cleaned["account"] = {k: "<redacted>" for k in cleaned["account"]}
    if "stored_login_organization_uuid" in cleaned:
        cleaned["stored_login_organization_uuid"] = "<redacted>"
    return cleaned


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )


class _MessageStream:
    """Reads raw JSON wire dicts from ClaudeSDKClient's underlying Query."""

    def __init__(self, client: ClaudeSDKClient) -> None:
        self._client = client
        self._queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._task = asyncio.create_task(self._pump())

    async def _pump(self) -> None:
        try:
            query_obj = self._client._query  # noqa: SLF001
            assert query_obj is not None
            async for raw in query_obj.receive_messages():
                await self._queue.put(raw)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self._queue.put({"_probe_stream_error": repr(exc)})
        finally:
            await self._queue.put(None)

    async def drain_idle(self, idle_seconds: float = 2.0) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while True:
            try:
                item = await asyncio.wait_for(self._queue.get(), timeout=idle_seconds)
            except asyncio.TimeoutError:
                break
            if item is None:
                break
            out.append(item)
        return out

    async def drain_until_result(
        self,
        *,
        timeout: float = 90.0,
        interrupt_after_events: int | None = None,
        interrupt_fallback_seconds: float = 3.0,
        post_reset_idle: float = 6.0,
    ) -> tuple[list[dict[str, Any]], bool]:
        messages: list[dict[str, Any]] = []
        timed_out = False
        interrupted = False
        saw_reset = False
        stream_event_count = 0
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        interrupt_at = (
            loop.time() + interrupt_fallback_seconds
            if interrupt_after_events is not None
            else None
        )

        while True:
            now = loop.time()
            remaining = deadline - now
            if remaining <= 0:
                timed_out = True
                break
            wait_for = remaining
            if not interrupted and interrupt_at is not None:
                wait_for = min(wait_for, max(0.05, interrupt_at - now))
            if saw_reset:
                wait_for = min(wait_for, post_reset_idle)

            try:
                item = await asyncio.wait_for(self._queue.get(), timeout=wait_for)
            except asyncio.TimeoutError:
                if not interrupted and interrupt_at is not None and loop.time() >= interrupt_at:
                    interrupted = True
                    await self._client.interrupt()
                    continue
                if saw_reset:
                    break
                timed_out = True
                break

            if item is None:
                break
            messages.append(item)
            msg_type = item.get("type")
            if msg_type == "stream_event":
                stream_event_count += 1
                if (
                    not interrupted
                    and interrupt_after_events is not None
                    and stream_event_count >= interrupt_after_events
                ):
                    interrupted = True
                    await self._client.interrupt()
            elif msg_type == "conversation_reset":
                saw_reset = True
            elif msg_type == "result":
                break
            elif "_probe_stream_error" in item:
                break

        return messages, timed_out

    async def close(self) -> None:
        if not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass


def _make_recorder() -> tuple[list[dict[str, Any]], Any]:
    calls: list[dict[str, Any]] = []

    async def can_use(
        tool_name: str, tool_input: dict[str, Any], ctx: ToolPermissionContext
    ) -> PermissionResultAllow:
        if tool_name == "AskUserQuestion":
            answers: dict[str, str] = {}
            for q in tool_input.get("questions", []) or []:
                q_text = str(q.get("question", ""))
                opts = q.get("options") or []
                first_label = str(opts[0].get("label", "Spaces")) if opts else "Spaces"
                answers[q_text] = first_label
            updated = {**tool_input, "answers": answers}
            res = PermissionResultAllow(updated_input=updated)
            returned = {"behavior": "allow", "updated_input": updated}
        else:
            res = PermissionResultAllow(updated_input=tool_input)
            returned = {"behavior": "allow", "updated_input": tool_input}

        calls.append(
            {
                "tool_name": tool_name,
                "input": tool_input,
                "context": _serialize_context(ctx),
                "returned": returned,
            }
        )
        return res

    return calls, can_use


async def _noop_hook(_inp: Any, _tid: Any, _ctx: Any) -> dict[str, Any]:
    return {}


async def _run_turn(
    client: ClaudeSDKClient,
    stream: _MessageStream,
    calls: list[dict[str, Any]],
    fixtures_dir: Path,
    label: str,
    prompt: str,
    *,
    timeout: float = 90.0,
    interrupt_after_events: int | None = None,
) -> dict[str, Any]:
    calls.clear()
    error: str | None = None
    messages: list[dict[str, Any]] = []
    timed_out = False
    try:
        await client.query(prompt)
        messages, timed_out = await stream.drain_until_result(
            timeout=timeout,
            interrupt_after_events=interrupt_after_events,
        )
    except Exception as exc:
        error = repr(exc)

    payload = {
        "label": label,
        "prompt": prompt,
        "messages": messages,
        "can_use_tool_calls": list(calls),
        "error": error,
        "timed_out": timed_out,
    }
    _write_json(fixtures_dir / f"{label}.json", payload)

    result_msg = next((m for m in reversed(messages) if m.get("type") == "result"), None)
    print(
        f"[{label}] msgs={len(messages)} can_use_tool={[c['tool_name'] for c in calls]} "
        f"timed_out={timed_out} error={error} "
        f"result_subtype={result_msg.get('subtype') if result_msg else None} "
        f"is_error={result_msg.get('is_error') if result_msg else None} "
        f"cost={result_msg.get('total_cost_usd') if result_msg else None}",
        flush=True,
    )
    return payload


def _extract_session_id(messages: list[dict[str, Any]]) -> str | None:
    for m in messages:
        sid = m.get("session_id")
        if isinstance(sid, str) and sid:
            return sid
    return None


def _extract_cost(messages: list[dict[str, Any]]) -> float | None:
    for m in reversed(messages):
        if m.get("type") == "result":
            return m.get("total_cost_usd")
    return None


async def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: uv run python tools/claude_probe.py <scratch_repo> [fixtures_dir]", file=sys.stderr)
        return 2

    repo = Path(sys.argv[1]).resolve()
    fixtures_dir = (
        Path(sys.argv[2]).resolve()
        if len(sys.argv) >= 3
        else Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "claude"
    )
    fixtures_dir.mkdir(parents=True, exist_ok=True)

    _scrub_env()
    cli_path = shutil.which("claude")
    if not cli_path:
        print("ERROR: claude not found on PATH", file=sys.stderr)
        return 1

    meta: dict[str, Any] = {
        "claude_cli_version": _claude_version(cli_path),
        "claude_agent_sdk_version": getattr(claude_agent_sdk, "__version__", "unknown"),
        "cli_path": cli_path,
    }
    print(
        f"Claude CLI: {meta['claude_cli_version']} | SDK: {meta['claude_agent_sdk_version']}",
        flush=True,
    )

    # ------------------------------------------------------------------
    # Session 1: default mode, haiku, low effort, partial messages on
    # ------------------------------------------------------------------
    calls, can_use = _make_recorder()
    opts1 = ClaudeAgentOptions(
        cwd=str(repo),
        cli_path=cli_path,
        model="haiku",
        effort="low",
        permission_mode="default",
        setting_sources=["user", "project", "local"],
        system_prompt={"type": "preset", "preset": "claude_code"},
        can_use_tool=can_use,
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[_noop_hook])]},
        max_buffer_size=64 * 1024 * 1024,
        include_partial_messages=True,
    )

    session_1_id: str | None = None
    session_1_last_cost: float | None = None

    async with ClaudeSDKClient(options=opts1) as client:
        info = await client.get_server_info()
        _write_json(fixtures_dir / "server_info.json", _redact_server_info(info))
        print(
            f"[server_info] keys={sorted(info.keys()) if info else None} "
            f"commands={len((info or {}).get('commands') or [])} "
            f"models={len((info or {}).get('models') or [])}",
            flush=True,
        )

        stream = _MessageStream(client)
        try:
            # 1. Plain reply
            p1 = await _run_turn(
                client, stream, calls, fixtures_dir, "plain_reply",
                "Reply with the single word: ok",
            )
            session_1_id = _extract_session_id(p1["messages"])

            # 2. Write then Edit
            p2 = await _run_turn(
                client, stream, calls, fixtures_dir, "write_edit",
                "Create the file a.txt containing the single word one with the Write tool, "
                "then use the Edit tool to change one to two. Reply 'done'.",
            )
            session_1_id = session_1_id or _extract_session_id(p2["messages"])

            # Capture context usage after real turns
            try:
                ctx_usage = await client.get_context_usage()
                _write_json(fixtures_dir / "context_usage.json", ctx_usage)
                print(
                    f"[context_usage] totalTokens={ctx_usage.get('totalTokens')} "
                    f"maxTokens={ctx_usage.get('maxTokens')} "
                    f"rawMaxTokens={ctx_usage.get('rawMaxTokens')}",
                    flush=True,
                )
            except Exception as exc:
                _write_json(fixtures_dir / "context_usage.json", {"error": repr(exc)})
                print(f"[context_usage] error={exc!r}", flush=True)

            # 3. AskUserQuestion
            await _run_turn(
                client, stream, calls, fixtures_dir, "ask_question",
                "Ask me, using the AskUserQuestion tool, whether I prefer tabs or spaces, "
                "with options Tabs and Spaces. Then reply with my answer in three words.",
            )

            # 4. Plan mode with ExitPlanMode
            await client.set_permission_mode("plan")
            await _run_turn(
                client, stream, calls, fixtures_dir, "plan_mode",
                "Make a two-line plan to append the word three to a.txt, then present it "
                "with ExitPlanMode. If it is approved, carry it out and reply 'done'.",
            )

            # 5. Interrupt
            p5 = await _run_turn(
                client, stream, calls, fixtures_dir, "interrupt",
                "Write the integers from 1 to 600, one per line, nothing else.",
                interrupt_after_events=15,
            )
            session_1_last_cost = _extract_cost(p5["messages"])
        finally:
            await stream.close()

    meta["session_1_id"] = session_1_id
    meta["session_1_last_cost_usd"] = session_1_last_cost

    # ------------------------------------------------------------------
    # Session 1 resumed: check replay, cost continuity, and slash commands
    # ------------------------------------------------------------------
    if session_1_id:
        calls_r, can_use_r = _make_recorder()
        opts_resume = ClaudeAgentOptions(
            cwd=str(repo),
            cli_path=cli_path,
            model="haiku",
            effort="low",
            permission_mode="default",
            resume=session_1_id,
            setting_sources=["user", "project", "local"],
            system_prompt={"type": "preset", "preset": "claude_code"},
            can_use_tool=can_use_r,
            hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[_noop_hook])]},
            max_buffer_size=64 * 1024 * 1024,
            include_partial_messages=True,
        )
        async with ClaudeSDKClient(options=opts_resume) as client:
            stream = _MessageStream(client)
            try:
                replayed_before_prompt = await stream.drain_idle(idle_seconds=2.0)
                print(
                    f"[resume] replayed_before_prompt={len(replayed_before_prompt)}",
                    flush=True,
                )
                calls_r.clear()
                await client.query("Reply with the single word: resumed")
                resume_msgs, resume_timed_out = await stream.drain_until_result(timeout=60.0)
                resume_cost = _extract_cost(resume_msgs)
                resume_payload = {
                    "label": "resume",
                    "resumed_from": session_1_id,
                    "session_1_last_cost_usd": session_1_last_cost,
                    "resume_first_cost_usd": resume_cost,
                    "replayed_before_prompt": replayed_before_prompt,
                    "prompt": "Reply with the single word: resumed",
                    "messages": resume_msgs,
                    "can_use_tool_calls": list(calls_r),
                    "error": None,
                    "timed_out": resume_timed_out,
                }
                _write_json(fixtures_dir / "resume.json", resume_payload)
                print(
                    f"[resume] msgs={len(resume_msgs)} prev_cost={session_1_last_cost} "
                    f"resume_cost={resume_cost}",
                    flush=True,
                )
                meta["resumed_session_id"] = _extract_session_id(resume_msgs)
                meta["resume_first_cost_usd"] = resume_cost

                # Slash commands: /compact, /model haiku, /agy-workers:status, /clear
                await _run_turn(
                    client, stream, calls_r, fixtures_dir, "slash_compact",
                    "/compact", timeout=90.0,
                )
                await _run_turn(
                    client, stream, calls_r, fixtures_dir, "slash_model",
                    "/model haiku", timeout=30.0,
                )
                await _run_turn(
                    client, stream, calls_r, fixtures_dir, "slash_plugin",
                    "/agy-workers:status", timeout=60.0,
                )
                await _run_turn(
                    client, stream, calls_r, fixtures_dir, "slash_clear",
                    "/clear", timeout=30.0,
                )
            finally:
                await stream.close()

    # ------------------------------------------------------------------
    # Session 2: permission_mode="auto", run one shell command
    # ------------------------------------------------------------------
    calls_a, can_use_a = _make_recorder()
    opts_auto = ClaudeAgentOptions(
        cwd=str(repo),
        cli_path=cli_path,
        model="haiku",
        effort="low",
        permission_mode="auto",
        setting_sources=["user", "project", "local"],
        system_prompt={"type": "preset", "preset": "claude_code"},
        can_use_tool=can_use_a,
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[_noop_hook])]},
        max_buffer_size=64 * 1024 * 1024,
        include_partial_messages=True,
    )
    try:
        async with ClaudeSDKClient(options=opts_auto) as client:
            stream = _MessageStream(client)
            try:
                pa = await _run_turn(
                    client, stream, calls_a, fixtures_dir, "auto_mode",
                    "Run the shell command `echo hello_from_auto` using the Bash tool, "
                    "then reply with the single word ok.",
                )
                meta["auto_session_id"] = _extract_session_id(pa["messages"])
                init_msg = next(
                    (
                        m
                        for m in pa["messages"]
                        if m.get("type") == "system" and m.get("subtype") == "init"
                    ),
                    None,
                )
                meta["auto_init_permission_mode"] = (
                    init_msg.get("permissionMode") if init_msg else None
                )
                meta["auto_can_use_tool_called"] = [
                    c["tool_name"] for c in pa["can_use_tool_calls"]
                ]
            finally:
                await stream.close()
    except Exception as exc:
        _write_json(
            fixtures_dir / "auto_mode.json",
            {
                "label": "auto_mode",
                "prompt": "Run the shell command `git status --short`",
                "messages": [],
                "can_use_tool_calls": list(calls_a),
                "error": repr(exc),
                "timed_out": False,
            },
        )
        meta["auto_mode_error"] = repr(exc)
        print(f"[auto_mode] connect/run failed: {exc!r}", flush=True)

    _write_json(fixtures_dir / "meta.json", meta)
    print("Probe complete. Meta:", json.dumps(meta, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
