import asyncio, base64, json, os, shutil, sys
from claude_agent_sdk import (ClaudeSDKClient, ClaudeAgentOptions, HookMatcher, PermissionResultAllow,
                              AssistantMessage, ResultMessage, SystemMessage, UserMessage)
for k in list(os.environ):
    if k.startswith("CLAUDE") or k in ("ANTHROPIC_API_KEY",): os.environ.pop(k)
repo = sys.argv[1]
def short(o, n=900):
    s = o if isinstance(o, str) else json.dumps(o, default=str)
    return s if len(s) <= n else s[:n] + "...(%d)" % len(s)
async def can_use(name, inp, ctx):
    print("CAN_USE_TOOL", name, short(inp, 400), "suggestions:", short(getattr(ctx, "suggestions", None), 300))
    return PermissionResultAllow(updated_input=inp)
async def keep(inp, tid, ctx): return {}
async def drain(c, label):
    async for m in c.receive_response():
        if isinstance(m, AssistantMessage):
            for b in m.content: print(label, "ASSISTANT", type(b).__name__, short(getattr(b, "text", None) or getattr(b, "input", None) or "", 300))
        elif isinstance(m, ResultMessage):
            print(label, "RESULT", short({"subtype": m.subtype, "cost": m.total_cost_usd, "usage": m.usage, "result": m.result,
                                          "model_usage": getattr(m, "model_usage", None)}, 1500))
        elif isinstance(m, SystemMessage):
            d = m.data
            if m.subtype == "init":
                print(label, "INIT keys", sorted(d.keys())); print(label, "INIT slash_commands", len(d.get("slash_commands", [])), short(d.get("slash_commands"), 500)); print(label, "INIT skills", short(d.get("skills"), 300))
            else: print(label, "SYSTEM", m.subtype, short(d, 400))
        else: print(label, type(m).__name__, short(getattr(m, "content", m), 400))
async def main():
    opts = ClaudeAgentOptions(cwd=repo, cli_path=shutil.which("claude"), model="haiku", setting_sources=["user", "project", "local"],
                              system_prompt={"type": "preset", "preset": "claude_code"}, can_use_tool=can_use,
                              hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[keep])]}, max_buffer_size=64 * 1024 * 1024)
    async with ClaudeSDKClient(options=opts) as c:
        info = await c.get_server_info()
        print("SERVER_INFO keys", sorted(info.keys()) if info else info)
        cmds = (info or {}).get("commands") or []
        print("SERVER_INFO commands", len(cmds), short(cmds[:6], 900))
        print("SERVER_INFO account keys", sorted(((info or {}).get("account") or {}).keys()), "models", short((info or {}).get("models"), 500))
        await c.query("/context"); await drain(c, "[slash]")
        img = base64.b64encode(open("red.png", "rb").read()).decode()
        async def one():
            yield {"type": "user", "message": {"role": "user", "content": [
                {"type": "text", "text": "What colour is the attached image? One word."},
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img}}]}, "parent_tool_use_id": None}
        await c.query(one()); await drain(c, "[image]")
        await c.query("Run the shell command `git status --short` and then ask me, using the AskUserQuestion tool, whether I prefer tabs or spaces. Then reply with my answer in three words."); await drain(c, "[tools]")
asyncio.run(main())
