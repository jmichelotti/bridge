"""Gated live probe for AgyAdapter through Manager (Task 10 Step 6).

Run ONLY after explicit operator approval ("4 turns on hydrogen-low, about 80k tokens")
against a scratch git repository (never a work repo):

    uv run python tools/agy_probe.py <scratch_repo>
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from bridge.adapters.agy import AgyAdapter, AgyAdapterSession
from bridge.ledger import Ledger
from bridge.manager import Manager


async def _wait_for_states(
    session: Any,
    wanted: set[str],
    *,
    timeout: float = 180.0,
) -> str:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if session.state in wanted:
            return str(session.state)
        await asyncio.sleep(0.1)
    raise TimeoutError(
        f"Timed out waiting for state in {wanted}; currently {session.state!r}"
    )


async def run_probe(scratch_repo: Path) -> int:
    data_dir = Path(tempfile.mkdtemp(prefix="bridge-agy-probe-data-"))
    prices_path = Path(__file__).resolve().parents[1] / "bridge" / "prices.json"
    ledger = Ledger(data_dir / "usage.sqlite", prices_path)
    recorded_turns: list[dict[str, Any]] = []

    def on_turn(sess: Any, usage: dict[str, Any]) -> None:
        recorded_turns.append({"session_id": sess.session_id, "usage": dict(usage)})
        ledger.record(
            sess.session_id,
            str(sess.folder),
            sess.harness,
            sess.options.get("effort"),
            usage,
            time.time(),
        )

    adapter = AgyAdapter()
    mgr = Manager(
        data_dir=data_dir,
        adapters={"agy": adapter},
        rules_path=data_dir / "rules.json",
        on_turn=on_turn,
        on_change=lambda: None,
        on_needs_you=lambda _s: None,
    )

    print(f"Scratch repo: {scratch_repo}")
    print(f"Probe data dir: {data_dir}")

    session = await mgr.create(
        scratch_repo,
        "agy",
        {"model": "gemini-4-hydrogen", "effort": "low"},
    )
    adapter_sess = session._adapter_session
    agent_info = adapter_sess.agent_info if isinstance(adapter_sess, AgyAdapterSession) else {}
    print("Opened agy session:", session.harness_session_id)
    print("Agent info:", json.dumps(agent_info))
    print("Initial options:", json.dumps(session.options))

    try:
        # (a) Create notes.txt + git tag probe1
        print("\n--- Turn (a): create notes.txt and git tag probe1 ---")
        seq_before_a = session.log.last_seq
        await session.send(
            session.incarnation,
            [
                {
                    "type": "text",
                    "text": (
                        "Create notes.txt containing hello, then run `git tag probe1`. "
                        "Reply in one short sentence when done."
                    ),
                }
            ],
        )
        state_a = await _wait_for_states(session, {"idle", "waiting", "failed"})
        recs_a = session.log.read(seq_before_a + 1)
        print(f"Turn (a) ended state={state_a}, records={len(recs_a)}")
        for r in recs_a:
            if r["kind"] in {
                "tool_started",
                "tool_updated",
                "request_opened",
                "request_closed",
                "usage",
                "turn_done",
                "error",
            }:
                print(" ", r["seq"], r["kind"], json.dumps(r["data"])[:220])
        if state_a == "waiting":
            print("WARNING: Turn (a) paused waiting for operator!")
            return 2

        # (b) run git push (no remote) -> expect permission request, deny it
        print("\n--- Turn (b): run git push (expect permission wait, then deny) ---")
        seq_before_b = session.log.last_seq
        await session.send(
            session.incarnation,
            [
                {
                    "type": "text",
                    "text": (
                        "Run `git push` (with BypassSandbox: true since push requires network). "
                        "If permission is denied, do not retry; report what happened in one sentence."
                    ),
                }
            ],
        )
        state_b = await _wait_for_states(session, {"waiting", "idle", "failed"})
        print(f"Turn (b) first pause state={state_b}")
        if state_b == "waiting":
            open_reqs = [
                r
                for r in session.log.read(seq_before_b + 1)
                if r["kind"] == "request_opened"
            ]
            req = open_reqs[-1]["data"]
            print("Permission request opened:", json.dumps(req)[:300])
            await session.answer(
                session.incarnation,
                req["request_id"],
                req["input_hash"],
                {"allow": False, "note": None},
            )
            state_b = await _wait_for_states(session, {"idle", "waiting", "failed"})
            print(f"Turn (b) after deny state={state_b}")
        recs_b = session.log.read(seq_before_b + 1)
        reply_b = "".join(r["data"]["text"] for r in recs_b if r["kind"] == "text")
        print("Turn (b) model reply:", reply_b)
        for r in recs_b:
            if r["kind"] in {
                "tool_started",
                "request_opened",
                "request_closed",
                "usage",
                "turn_done",
                "error",
            }:
                print(" ", r["seq"], r["kind"], json.dumps(r["data"])[:220])

        # (c) /compact
        print("\n--- Turn (c): /compact ---")
        seq_before_c = session.log.last_seq
        await session.send(session.incarnation, [{"type": "text", "text": "/compact"}])
        state_c = await _wait_for_states(session, {"idle", "waiting", "failed"})
        recs_c = session.log.read(seq_before_c + 1)
        reply_c = "".join(r["data"]["text"] for r in recs_c if r["kind"] == "text")
        print(f"Turn (c) ended state={state_c}, reply={reply_c[:200]!r}")
        for r in recs_c:
            if r["kind"] in {"history_cleared", "context", "usage", "turn_done", "error"}:
                print(" ", r["seq"], r["kind"], json.dumps(r["data"])[:220])

        # (d) stop, resume via Manager.resume, send "Reply with the single word ok"
        print("\n--- Turn (d): stop, Manager.resume (session/load), then 'ok' ---")
        await session.stop()
        seq_after_stop = session.log.last_seq
        turns_before_resume = len(recorded_turns)

        resumed = await mgr.resume(session.session_id)
        resumed_adapter = resumed._adapter_session
        loaded_opts = (
            resumed_adapter.loaded_options
            if isinstance(resumed_adapter, AgyAdapterSession)
            else None
        )
        load_res = (
            resumed_adapter.load_result
            if isinstance(resumed_adapter, AgyAdapterSession)
            else None
        )
        recs_during_resume = resumed.log.read(seq_after_stop + 1)
        print("session/load raw result keys:", sorted((load_res or {}).keys()))
        print("Options reported by session/load BEFORE re-apply:", json.dumps(loaded_opts))
        print("Options active AFTER resume open:", json.dumps(resumed.options))
        print(
            "Records logged during resume:",
            [(r["seq"], r["kind"]) for r in recs_during_resume],
        )
        print(
            "Usage rows added during resume (expect 0):",
            len(recorded_turns) - turns_before_resume,
        )

        seq_before_d = resumed.log.last_seq
        await resumed.send(
            resumed.incarnation,
            [{"type": "text", "text": "Reply with the single word ok"}],
        )
        state_d = await _wait_for_states(resumed, {"idle", "waiting", "failed"})
        recs_d = resumed.log.read(seq_before_d + 1)
        reply_d = "".join(r["data"]["text"] for r in recs_d if r["kind"] == "text")
        print(f"Turn (d) ended state={state_d}, reply={reply_d!r}")
        for r in recs_d:
            if r["kind"] in {"usage", "turn_done", "state", "error", "options"}:
                print(" ", r["seq"], r["kind"], json.dumps(r["data"])[:220])

        print("\n--- Summary ---")
        print(f"Total ledger turns recorded: {len(recorded_turns)} (expected 4)")
        print("Ledger totals by model:", json.dumps(ledger.totals(0.0, "model"), indent=2))
        return 0
    finally:
        await mgr.stop_all()


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: uv run python tools/agy_probe.py <scratch_repo>", file=sys.stderr)
        return 2
    scratch = Path(sys.argv[1]).resolve()
    if not scratch.is_dir():
        print(f"Not a directory: {scratch}", file=sys.stderr)
        return 2
    return asyncio.run(run_probe(scratch))


if __name__ == "__main__":
    raise SystemExit(main())
