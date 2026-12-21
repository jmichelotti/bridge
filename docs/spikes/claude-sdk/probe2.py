import asyncio, json, os, shutil, sys
from claude_agent_sdk import (ClaudeSDKClient, ClaudeAgentOptions, HookMatcher, PermissionResultAllow,
                              AssistantMessage, ResultMessage, SystemMessage, UserMessage)
for k in list(os.environ):
    if k.startswith("CLAUDE") or k == "ANTHROPIC_API_KEY": os.environ.pop(k)
repo = sys.argv[1]
def short(o, n=700):
    s = o if isinstance(o, str) else json.dumps(o, default=str)
    return s if len(s) <= n else s[:n] + "...(%d)" % len(s)
async def can_use(name, inp, ctx):
    print("  CAN_USE_TOOL", name, short(inp, 600), "| suggestions:", short(getattr(ctx, "suggestions", None), 300))
    return PermissionResultAllow(updated_input=inp)
async def keep(inp, tid, ctx): return {}
shown_init = [False]
async def drain(c, label):
    async for m in c.receive_response():
        if isinstance(m, AssistantMessage):
            for b in m.content:
                t = type(b).__name__
                if t == "ToolUseBlock": print(label, "TOOL_USE", b.name, short(b.input, 500))
                elif t == "TextBlock": print(label, "TEXT", short(b.text, 200))
        elif isinstance(m, UserMessage):
            c2 = m.content if isinstance(m.content, list) else [m.content]
            for b in c2: print(label, "USER", type(b).__name__, short(getattr(b, "content", b), 500), "| tool_use_result:", short(getattr(m, "tool_use_result", None), 600))
        elif isinstance(m, ResultMessage):
            print(label, "RESULT", m.subtype, "is_error", m.is_error, "cost", m.total_cost_usd, "turns", m.num_turns, short(m.result or "", 150))
        elif isinstance(m, SystemMessage):
            if m.subtype == "init":
                if not shown_init[0]:
                    shown_init[0] = True
                    print(label, "INIT terminal_slash_commands", short(m.data.get("terminal_slash_commands"), 3000))
                    print(label, "INIT permissionMode", m.data.get("permissionMode"), "model", m.data.get("model"))
                else: print(label, "INIT again: permissionMode", m.data.get("permissionMode"), "model", m.data.get("model"))
            elif m.subtype in ("hook_started", "hook_response", "hook_progress", "thinking_tokens"): pass
            else: print(label, "SYSTEM", m.subtype, short(m.data, 400))
        else: print(label, type(m).__name__)
async def main():
    opts = ClaudeAgentOptions(cwd=repo, cli_path=shutil.which("claude"), model="haiku", effort="low", setting_sources=["user", "project", "local"],
                              system_prompt={"type": "preset", "preset": "claude_code"}, can_use_tool=can_use,
                              hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[keep])]}, max_buffer_size=64 * 1024 * 1024)
    async with ClaudeSDKClient(options=opts) as c:
        await c.query("Create the file a.txt containing the single word one with the Write tool, then use the Edit tool to change one to two. Reply 'done'."); await drain(c, "[edit]")
        try: print("CONTEXT_USAGE", short(await c.get_context_usage(), 700))
        except Exception as e: print("CONTEXT_USAGE failed", repr(e))
        try:
            await c.set_permission_mode("plan"); print("set_permission_mode(plan) ok")
        except Exception as e: print("set_permission_mode failed", repr(e))
        await c.query("Make a two-line plan to append the word three to a.txt, then present it with ExitPlanMode. If it is approved, carry it out and reply 'done'."); await drain(c, "[plan]")
        try:
            await c.set_model("sonnet"); print("set_model(sonnet) ok")
        except Exception as e: print("set_model failed", repr(e))
        await c.query("Reply with the single word: ok"); await drain(c, "[model]")
        await c.set_model("haiku")
        await c.query("Write the integers from 1 to 600, one per line, nothing else.")
        t = asyncio.create_task(drain(c, "[interrupt]"))
        await asyncio.sleep(4); await c.interrupt(); print("interrupt() sent"); await t
        await c.query("Reply with the single word: after"); await drain(c, "[after]")
asyncio.run(main())
