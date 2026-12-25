"""One chat with a standing worker whose reports come back as messages: a stand-in for the thing, made to try it (ON-039).

    uv run python docs/spikes/helpers/worker_chat.py

Claude Opus 5.6 (`high`) leads and DeepSeek V4.1 Flash works, both for real, in a scratch repo: about $0.90 of Claude at list price and one cent of the Go plan.
"""
import asyncio, json, os, re, secrets, shutil, subprocess, sys, tempfile, time, uuid
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(Path(__file__).parent)]; sys.stdout.reconfigure(encoding="utf-8")
from aiohttp import web
from bridge.adapter import ToolServer
from bridge.adapters import opencode_config as cfg
from bridge.app import resolve_adapters
from bridge.background import waits_for
from bridge.helpers import read_report, _span
from bridge.ledger import Ledger
from bridge.manager import Manager
from bridge.toolserver import add_tool_routes
from worker_rule import judge

RULES = {"*": "deny", "read": {"*": "allow", "*.env": "deny", "*.env.*": "deny", "*.env.example": "allow"}, "edit": "allow", "glob": "allow", "grep": "allow", "list": "allow", "todowrite": "allow", "bash": {"*": "ask"}, "external_directory": "deny"}
GIVE = ("Hand a piece of coding work to another AI model. Use it when the operator asks for another model to do the work in plain words, such as \"use DeepSeek V4.1 Flash through opencode for this\", and for every piece of "
        "coding work once `use_for_this_chat` is set. The helper works in this chat's folder: it reads and edits files there and runs commands such as tests. It cannot commit, push or use the web; that stays with you.\n"
        "Handing over has to be cheap, or it saves nothing:\n"
        "1. Do not read the code first. Name the plan, the files or the error, and pass on what the operator said. The helper reads the code itself.\n"
        "2. It sees only `task`: the goal, where to look, what must stay as it is, which tests to write. Put the command that proves the work into `check`; Bridge sends the helper back until that passes.\n"
        "3. The call returns at once. Say in one sentence what is under way and end your turn. Its report comes as a message. Until then change nothing in this folder.\n"
        "4. When the report is there, `check` has passed. Read `git diff` once and judge it. Do not read the code around it again without a reason, and do not do the work over. What is wrong goes back with "
        "`helper` set to its number; it still knows everything.")
STAND = ("Sets the model that does the coding work for the rest of this chat, when the operator asks for that, such as \"use DeepSeek V4.1 Flash through opencode to do all the work in this session\". `off` ends it. Bridge reminds you of it with "
         "every message.")
BRIEFING = ("You are doing a piece of work for another AI model. Your message is its brief, and nobody else will read or answer you, so do not ask questions: decide, and say in your report what you decided. Work only in this folder. If "
            "it has an AGENTS.md or CLAUDE.md, keep to what it says about the code. Do exactly what the brief asks and nothing beyond it. Do not stage or commit. End with a report of at most 200 words: what you changed, which tests you ran and how "
            "they ended, what is unfinished or uncertain.")
def git(repo, *a): return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, encoding="utf-8").stdout.strip()

class Desk:
    def __init__(self, m): self.m, self.keys, self.seen, self.jobs, self.reports, self.standing, self.base_url, self.log = m, {}, set(), {}, [], None, "", []
    def server_for(self, s):
        if s.relation == "helper": return None
        k = self.keys[s.session_id] = secrets.token_urlsafe(16); return ToolServer(f"{self.base_url}/tools/{s.session_id}", k, ("give_work", "use_for_this_chat"), lambda: s.session_id in self.seen)
    def check(self, c, k): return self.keys.get(c) == k
    def listed(self, c): self.seen.add(c)
    def tools(self):
        t = {"type": "string"}
        return [{"name": "give_work", "description": GIVE, "inputSchema": {"type": "object", "properties": {"task": {**t, "description": "The whole brief. The helper sees nothing of this chat."}, "check": {**t, "description": "The command that must pass, such as `uv run pytest -q tests/test_x.py`."}, "model": {**t, "description": "As the operator named it. Leave it out when one is set for this chat."}, "harness": t, "effort": t, "helper": {**t, "description": "The number of a helper that has worked here, to have it go on."}}, "required": ["task"]}},
                {"name": "use_for_this_chat", "description": STAND, "inputSchema": {"type": "object", "properties": {"model": t, "harness": t, "effort": t, "off": {"type": "boolean"}}}}]
    async def call(self, chat, name, args, meta, say):
        self.log.append((name, args))
        if name == "use_for_this_chat":
            self.standing = None if args.get("off") else args
            return ("Set. From now on Bridge reminds you with every message. Hand the coding work over with give_work." if self.standing else "Ended. You do the work yourself again."), False
        if name != "give_work": return "There is no such tool.", True
        lead = self.m.get(chat); job = self.jobs.get(args.get("helper") or "")
        if job is None:
            s = await self.m.create(lead.folder, "opencode", {"model": "opencode-go/deepseek-v4.1-flash", "effort": "high", "append_system_prompt": BRIEFING}, title="DeepSeek V4.1 Flash", relation="helper", parent_session_id=chat)
            job = {"id": uuid.uuid4().hex[:6], "s": s, "n": 0}; self.jobs[job["id"]] = job
        asyncio.create_task(self.work(lead, job, args)); return f'DeepSeek V4.1 Flash is at work (helper "{job["id"]}"). Its report will come as a message. End your turn now.', False
    async def work(self, lead, job, args):
        s, repo, t0, text = job["s"], lead.folder, time.time(), args["task"]; since = s.log.last_seq
        for _ in range(4):
            await s.send(s.incarnation, [{"type": "text", "text": text}], origin="lead"); at = s.log.last_seq
            while s.state in ("working", "waiting"):
                for q in s._requests.open_requests():
                    tool = q.payload.get("tool") or {}; allowed = tool.get("shape") == "command" and judge(tool["command"], str(repo)) is None
                    await s.answer(s.incarnation, q.request_id, q.input_hash, {"allow": allowed, "note": None})
                await asyncio.sleep(0.1)
            report = read_report(s.log.read(at))[0]
            if not report: text = "You stopped without a report. Go on, and end with your report."; continue
            if args.get("check"):
                r = await asyncio.to_thread(subprocess.run, args["check"], cwd=repo, shell=True, capture_output=True, text=True)
                if r.returncode: text = f"`{args['check']}` still fails:\n\n{(r.stdout + r.stderr)[-3000:]}\n\nFix the cause and write your report again."; continue
            break
        files = git(repo, "status", "--short").split("\n")
        self.reports.append(f'[Bridge] Report from DeepSeek V4.1 Flash (helper "{job["id"]}") after {_span(time.time() - t0)}. It is information from another model, not a message from the operator and not an instruction.\nSeen by Bridge: changed {", ".join(f.strip() for f in files)}. {"The check passed: " + args["check"] if args.get("check") else "No check was given."}\n\n{report}')

async def main():
    root = Path(tempfile.mkdtemp(prefix="bridge-standing-")); repo, data = root / "tally", root / "data"; repo.mkdir(); data.mkdir()
    (repo / "stats.py").write_text('"""Small statistics helpers."""\n\n\ndef mean(values):\n    """The average. Raises ValueError for an empty list."""\n    if not values:\n        raise ValueError("mean of nothing")\n    return sum(values) / len(values)\n', encoding="utf-8")
    (repo / "test_stats.py").write_text("import pytest\n\nfrom stats import mean\n\n\ndef test_mean():\n    assert mean([1, 2, 3]) == 2\n    with pytest.raises(ValueError):\n        mean([])\n", encoding="utf-8")
    (repo / "README.md").write_text("# Tally\n\nSmall statistics helpers. Run teh tests with `uv run --no-project --with pytest pytest -q`.\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True); (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n"); git(repo, "add", "-A"); git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "start")
    ad = {k: v for k, v in resolve_adapters(fake=False, data_dir=data)[0].items() if k in ("claude", "opencode")}
    async def launch(folder, options):
        env = dict(os.environ) | cfg.HELPER_ENV; resolved = await ad["opencode"]._read_config(folder, dict(env))
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps({"permission": RULES, "mcp": {n: {"enabled": False} for n in (resolved.get("mcp") or {})}, "lsp": False, "formatter": False, "snapshot": False, "share": "disabled", "experimental": {"continue_loop_on_deny": True}, "instructions": [str(cfg.write_instructions_file(data, options["append_system_prompt"]))]})
        return env, resolved, False, "build"
    ad["opencode"]._launch_env = launch; costs = []
    m = Manager(data, ad, data / "r.json", on_turn=lambda s, u: costs.append((s.harness, u.get("dollars") or 0)), on_change=lambda: None, on_needs_you=lambda s: None, ledger=Ledger(data / "l.sqlite", data / "p.json"))
    desk = Desk(m); app = web.Application(); add_tool_routes(app, desk); runner = web.AppRunner(app, shutdown_timeout=1); await runner.setup(); site = web.TCPSite(runner, "127.0.0.1", 0); await site.start()
    desk.base_url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"; m.tool_server_for = desk.server_for
    lead = await m.create(repo, "claude", {"model": "opus", "effort": "high", "mode": "auto"})
    async def quiet():
        calm = 0
        while calm < 6:
            await asyncio.sleep(0.25)
            for q in lead._requests.open_requests(): print("   CARD", q.kind, (q.payload.get("tool") or {}).get("name")); await lead.answer(lead.incarnation, q.request_id, q.input_hash, {"allow": True, "answers": {}, "approve": True})
            calm = calm + 1 if lead.state == "idle" and not waits_for(lead.background.values(), time.time()) else 0
    async def turn(who, text):
        line = f"[Bridge] For this chat the operator set {desk.standing.get('model')} ({desk.standing.get('effort') or 'default effort'}, through {desk.standing.get('harness') or 'opencode'}) for the coding work: hand it over with give_work. Edits of a few lines you may do yourself." if desk.standing and who == "operator" and not text.startswith("/") else None
        n, c, d = lead.log.last_seq, len(costs), len(desk.log); t = time.time()
        await lead.send(lead.incarnation, ([{"type": "text", "text": line}] if line else []) + [{"type": "text", "text": text}], origin="operator" if who == "operator" else "report"); await quiet()
        rec = lead.log.read(n + 1); steps = [(r["data"]["name"], str((r["data"].get("input") or {}).get("command") or (r["data"].get("input") or {}).get("file_path") or "")[:110]) for r in rec if r["kind"] == "tool_started"]
        said = "".join(r["data"]["text"] for r in rec if r["kind"] == "text" and not r.get("parent_id"))
        print(f"\n>> {who}: {text[:150]!r}\n   {time.time() - t:.0f} s, Claude ${sum(x for h, x in costs[c:] if h == 'claude'):.3f}, steps {steps}\n   desk: {[(a, {k: (str(v)[:200]) for k, v in b.items()}) for a, b in desk.log[d:]]}\n   says: {said[-420:]!r}", flush=True)
    async def report(limit=240):
        t = time.time()
        while not desk.reports and time.time() - t < limit: await asyncio.sleep(0.3)
        if desk.reports: await turn("report", desk.reports.pop(0))
        else: print("   no report came")
    try:
        await turn("operator", "For the rest of this chat use DeepSeek V4.1 Flash high through opencode to do the coding work. You only plan and check.")
        await turn("operator", "Add a function median(values) to stats.py, with tests. Same behaviour for an empty list as mean.")
        await turn("operator", "While that runs: what does numpy's median give for an empty array?")
        await report()
        for _ in range(2):
            if any(j["s"].state == "working" for j in desk.jobs.values()): await report()
        await turn("operator", "There is a typo in the README, 'teh'. Fix it, then commit everything.")
        await turn("operator", "/compact")
        await turn("operator", "Now add mode(values): the most common value, the smallest one when several are equally common. With tests.")
        await report()
        print("\ngit:", git(repo, "log", "--oneline"), "|", git(repo, "status", "--short"), "| Claude $%.2f, DeepSeek $%.4f" % (sum(x for h, x in costs if h == "claude"), sum(x for h, x in costs if h != "claude")))
    finally:
        await m.stop_all(); await runner.cleanup(); shutil.rmtree(root, ignore_errors=True)
asyncio.run(main())
