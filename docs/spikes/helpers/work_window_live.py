"""Work handed over for real, in a sandboxed Bridge with its window, with the Deck open all the time (ON-039).

    uv run python docs/spikes/helpers/work_window_live.py chat OUT       Claude Opus 5.6 leads, DeepSeek V4.1 Flash works, GLM 5.3 reviews one piece (about $1.10 of Claude)
    uv run python docs/spikes/helpers/work_window_live.py setting OUT [sonnet]    the setting for new chats, one simple request and one delicate one (about $0.50, less with sonnet)
    uv run python docs/spikes/helpers/work_window_live.py ends OUT       interrupt, stop, a check that cannot pass, Bridge closed in the middle; Haiku leads (about $0.02)
    uv run python docs/spikes/helpers/work_window_live.py review OUT     one piece with a review by GLM 5.3; Haiku leads (about $0.02)

Each also costs a cent or two of opencode's Go plan. OUT gets pictures of the Deck, the logs of all chats and what the Deck said over time.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.stdout.reconfigure(encoding="utf-8")
from bridge.testkit import Sandbox

HOME = Path.home()
SETTINGS = [HOME / ".claude" / "settings.json", HOME / ".config" / "opencode" / "opencode.jsonc", HOME / ".local" / "share" / "opencode" / "auth.json"]
DEEPSEEK = "opencode-go/deepseek-v4.1-flash"
CHECK = "uv run --no-project --with pytest pytest -q"


def hashes() -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:12] for p in SETTINGS if p.is_file()}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8").stdout.strip()


def scratch(repo: Path) -> Path:
    repo.mkdir()
    (repo / "stats.py").write_text('"""Small statistics helpers."""\n\n\ndef mean(values):\n    """The average. Raises ValueError for an empty list."""\n    if not values:\n        raise ValueError("mean of nothing")\n    return sum(values) / len(values)\n', encoding="utf-8")
    (repo / "test_stats.py").write_text("import pytest\n\nfrom stats import mean\n\n\ndef test_mean():\n    assert mean([1, 2, 3]) == 2\n    with pytest.raises(ValueError):\n        mean([])\n", encoding="utf-8")
    (repo / "README.md").write_text(f"# Tally\n\nSmall statistics helpers. Run teh tests with `{CHECK}`.\n", encoding="utf-8")
    (repo / "never.py").write_text('raise SystemExit("this check never passes")\n', encoding="utf-8")
    (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "start")
    return repo


class Run:
    def __init__(self, app: Any, out: Path) -> None:
        self.app, self.out, self.began = app, out, time.time()
        self.sid = ""
        self.moments: list[tuple[float, dict[str, tuple[str, str, str]]]] = []  # what the Deck said, whenever it changed

    async def ws(self, op: str, **args: Any) -> Any:
        return await self.app.eval(f"window.__bridge.actions.ws.call({json.dumps(op)}, {json.dumps(args)})", timeout=120)

    async def open(self, repo: Path, **options: str) -> None:
        self.sid = (await self.ws("create", folder=str(repo), harness="claude", options=options))["session_id"]
        await self.until(lambda: self.state()["state"] == "idle", 60)

    def log(self, sid: str = "") -> list[dict[str, Any]]:
        path = self.app.paths.data / "sessions" / (sid or self.sid) / "events.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def state(self, sid: str = "") -> dict[str, Any]:
        return next((r["data"] for r in reversed(self.log(sid)) if r["kind"] == "state"), {"state": "starting"})

    async def until(self, test: Any, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                if test():
                    return True
            except (OSError, ValueError, IndexError):
                pass
            await asyncio.sleep(0.25)
        print(f"   !! gave up waiting after {seconds:.0f} s", flush=True)
        return False

    async def say(self, text: str) -> None:
        await self.ws("send", session=self.sid, incarnation=self.state()["incarnation"], blocks=[{"type": "text", "text": text}])

    async def turn(self, text: str, seconds: float = 240) -> None:
        """Say something and wait for the end of that turn, not for work it hands over."""
        done = sum(r["kind"] == "turn_done" for r in self.log())
        since, t = self.log()[-1]["seq"], time.monotonic()
        await self.say(text)
        await self.until(lambda: sum(r["kind"] == "turn_done" for r in self.log()) > done and self.state()["state"] == "idle", seconds)
        self.tell(f"you: {text[:160]!r}", since, t)

    async def reports(self, seconds: float = 1500) -> None:
        """Wait until all work is done and Claude has dealt with its reports."""

        def quiet() -> bool:
            log = self.log()
            work = {r["data"]["question"] for r in log if r["kind"] == "helper_call" and r["data"]["kind"] == "work"}  # the answer to a question comes in its call
            told = {n for r in log if r["kind"] == "user_message" for n in r["data"].get("reports", [])}
            return work <= told and self.state()["state"] == "idle"

        since, t = self.log()[-1]["seq"], time.monotonic()
        await self.until(quiet, seconds)
        self.tell("the work, and Claude's turns for its reports", since, t)

    def tell(self, title: str, since: int, t: float) -> None:
        log = [r for r in self.log() if r["seq"] > since]
        print(f"\n>> {title}   ({time.monotonic() - t:.0f} s)", flush=True)
        for r in log:
            d = r["data"]
            if r["kind"] == "tool_started" and not r["parent_id"]:
                given = d.get("input") or {}
                what = given.get("task") or given.get("command") or given.get("file_path") or given.get("skill") or ""
                more = {k: v for k, v in given.items() if k in ("check", "helper", "reviewer", "model", "effort", "harness")}
                print(f"   step  {d['title'][:90]}  {json.dumps(more) if more else ''}\n         {' '.join(str(what).split())[:600]}")
            elif r["kind"] == "request_opened":
                print("   CARD ", d.get("kind"), json.dumps(d.get("tool"))[:300])
            elif r["kind"] == "helper_review":
                print(f"   review by {d['model_label']}: {d['state']} {d['reason'] or ''} {' '.join(d['text'].split())[:900]}")
            elif r["kind"] == "helper_report":
                print("   report", json.dumps({k: d.get(k) for k in ("outcome", "reason", "check", "files", "seen", "review", "seconds", "meanwhile", "not_recorded")}))
                print(f"         {' '.join(d['text'].split())[:700]}")
            elif r["kind"] == "error":
                print("   ERROR", d.get("message"))
            elif r["kind"] == "user_message" and d.get("origin") == "report":
                print(f"   -- a report starts a turn ({len(d['blocks'][0]['text'])} characters)")
        said = "".join(r["data"]["text"] for r in log if r["kind"] == "text" and not r["parent_id"])
        print(f"   says: {' '.join(said.split())[:900]!r}\n   Claude so far: ${self.cost():.3f}", flush=True)

    def cost(self) -> float:
        return sum(r["data"].get("dollars") or 0 for r in self.log() if r["kind"] == "usage")

    # ---- the Deck ----

    async def watch(self) -> None:
        last: Any = None
        while True:
            try:
                agents = await self.app.eval("window.__bridge.deckCtrl.agents().map((a) => [a.id, a.title || a.model, a.kind, a.state, a.doing])")
                now = {a[0]: (f"{a[1]} ({a[2]})", a[3], a[4]) for a in agents}
                if now != last:
                    self.moments.append((time.time(), now))
                    last = now
            except Exception:  # Bridge is starting anew
                pass
            await asyncio.sleep(0.4)

    async def picture(self, name: str) -> None:
        await self.app.screenshot(self.out / f"{name}.png")

    async def when(self, words: str, name: str, seconds: float = 900) -> None:
        """A picture as soon as somebody on the Deck says this."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.moments and any(words in f"{who} {state} {doing}" for who, state, doing in self.moments[-1][1].values()):
                await asyncio.sleep(0.6)
                await self.picture(name)
                return
            await asyncio.sleep(0.3)
        print(f"   !! the Deck never said {words!r}")

    def check_the_deck(self) -> None:
        """From a hand-over to its report the helper has to be at work, or waiting for its reviewer, and an idle chat has to wait for it. A reviewer has to be at work until its points are there."""
        wrong = 0
        log = self.log()
        for begun in (r for r in log if r["kind"] == "helper_review" and r["data"]["state"] == "reading"):
            over = next((r for r in log if r["kind"] == "helper_review" and r["seq"] > begun["seq"]), None)
            for at, agents in self.moments:
                if over is None or not begun["ts"] + 1.5 < at < over["ts"] - 0.3:
                    continue
                reviewer, helper = agents.get(f"s:{begun['data']['reviewer_id']}"), agents.get(f"s:{begun['data']['helper_id']}")
                if reviewer is None or reviewer[1] != "working" or helper is None or helper[1] != "waiting":
                    wrong += 1
                    print(f"   !! the Deck during the review: reviewer {reviewer}, helper {helper}")
        for call in (r for r in log if r["kind"] == "helper_call"):
            report = next((r for r in log if r["kind"] == "helper_report" and r["data"]["question"] == call["data"]["question"]), None)
            if report is None:
                continue
            for at, agents in self.moments:
                if not call["ts"] + 1.5 < at < report["ts"] - 0.3:
                    continue
                helper, lead = agents.get(f"s:{call['data']['helper_id']}"), agents.get(f"s:{self.sid}")
                if helper is None or helper[1] not in ("working", "waiting") or lead is None or lead[1] not in ("working", "waiting"):
                    wrong += 1
                    print(f"   !! the Deck at {at - call['ts']:.1f} s of piece {call['data']['question']}: helper {helper}, chat {lead}")
        print(f"   the Deck: {len(self.moments)} different moments, {wrong} of them wrong")
        lines = [f"{at - self.began:7.1f}  " + "  |  ".join(f"{who}: {state}, {doing}" for who, state, doing in agents.values()) for at, agents in self.moments]
        (self.out / "deck.txt").write_text("\n".join(lines), encoding="utf-8")

    def programs(self) -> dict[str, int]:
        """How many of each program run in the sandbox."""
        pids = ",".join(map(str, self.app.pids()))
        names = subprocess.run(["powershell", "-NoProfile", "-Command", f"Get-Process -Id {pids} -ErrorAction SilentlyContinue | ForEach-Object ProcessName"], capture_output=True, text=True).stdout.split()
        return {name: names.count(name) for name in sorted(set(names))}

    def keep_logs(self) -> None:
        shutil.copytree(self.app.paths.data / "sessions", self.out / "sessions", dirs_exist_ok=True)
        shutil.copy(self.app.paths.data / "ledger.sqlite", self.out / "ledger.sqlite")


async def chat(run: Run, repo: Path) -> None:
    await run.open(repo, model="opus", effort="high", mode="auto")
    first = asyncio.create_task(run.when("Editing stats.py", "deck_1_working", 240))
    await run.turn("For the rest of this chat use DeepSeek V4.1 Flash high through opencode to do the coding work. You only plan and check. First task: add a function median(values) to stats.py, with tests. Same behaviour for an empty list as mean.")
    await run.turn("While that runs: what does numpy's median give for an empty array? One sentence.")
    await run.reports()
    await first
    await run.picture("deck_2_report")
    await run.turn("There is a typo in the README, 'teh'. Fix it, then commit everything.")
    await run.turn("/compact")
    await run.turn("Now add mode(values): the most common value, the smallest one when several are equally common. With tests.")
    await run.reports()
    reading = asyncio.create_task(run.when("Waiting for GLM", "deck_3_reviewing", 900))
    await run.turn(
        "Next, a bigger one: a module csvstats.py with a command line. `python csvstats.py FILE COLUMN` prints mean, median and mode of that column. Skip empty cells. When the file or the column is not there, "
        "or a cell is no number, say what is wrong and use exit code 2. With tests. And have GLM 5.3 review it."
    )
    await run.reports()
    await reading
    await run.picture("deck_4_reviewed")
    print("\ngit:", git(repo, "log", "--oneline"), "|", git(repo, "status", "--short"))


async def setting(run: Run, repo: Path) -> None:
    await run.ws("probe", harness="opencode")
    await run.ws("save_settings", patch={"new_chat_worker": {"harness": "opencode", "model": DEEPSEEK, "effort": "high", "reviewer": None}})
    await run.open(repo, model=(sys.argv[3:] or ["opus"])[0], effort="high", mode="auto")
    await run.turn("Add a function spread(values) to stats.py: the largest value minus the smallest. With tests, and the same behaviour for an empty list as mean.")
    await run.reports()
    await run.turn("Now something several threads will use: a class RunningMean in stats.py, with add(value) and mean(). Many threads call both at the same time, and mean() must never be wrong or count half an add. With a test.")
    await run.reports()


async def ends(run: Run, repo: Path) -> None:
    await run.open(repo, model="haiku", effort="low", mode="auto")
    slow = "Use DeepSeek V4.1 Flash through opencode for this, and end your turn once it is at work: write numbers.md with one short paragraph on each of the numbers from 1 to 40, one file write per number, in order. No check."
    await run.turn(slow)

    def helper() -> str:
        return [r for r in run.log() if r["kind"] == "helper_call"][-1]["data"]["helper_id"]

    await run.until(lambda: any(r["kind"] == "tool_started" for r in run.log(helper())), 120)
    await run.say("Count from 1 to 3000, one number per line, and nothing else.")
    await run.until(lambda: run.state()["state"] == "working" and any(r["kind"] in ("text", "thinking") for r in run.log()[-4:]), 30)
    await run.ws("interrupt", session=run.sid, incarnation=run.state()["incarnation"])
    await run.until(lambda: run.state()["state"] == "idle", 20)
    await asyncio.sleep(2)
    print("\n>> interrupted a side talk: the helper is", run.state(helper()), "and reports:", sum(r["kind"] == "helper_report" for r in run.log()), "| programs", run.programs())
    since, t = run.log()[-1]["seq"], time.monotonic()
    await run.ws("stop", session=helper())
    await run.until(lambda: run.log()[-1]["kind"] == "helper_report" or any(r["kind"] == "helper_report" for r in run.log()), 30)
    run.tell("stopped the helper", since, t)
    await asyncio.sleep(3)
    held = await run.app.eval(f"window.__bridge.store.sessions.get({json.dumps(run.sid)}).held_reports")
    print("   held:", held, "| programs", run.programs())
    await run.turn("How far did it get? One sentence.")

    await run.turn("Use DeepSeek V4.1 Flash through opencode for this, and end your turn once it is at work: write one line into hello.txt. The check is `python never.py`. It must not change never.py.")
    await run.reports(600)

    await run.turn(slow.replace("numbers.md", "again.md"))
    await run.until(lambda: any(r["kind"] == "tool_started" for r in run.log(helper())[-40:]), 120)
    print("\n>> Bridge is closed and opened again in the middle of it")
    await run.app.restart()
    await run.app.click("#btn-nav-deck")
    report = [r["data"] for r in run.log() if r["kind"] == "helper_report"][-1]
    print("   report:", {k: report[k] for k in ("outcome", "reason", "files", "seconds")})
    await run.ws("resume", session=run.sid)
    await run.until(lambda: run.state()["state"] == "idle", 60)
    await run.turn("What happened to the last piece of work? One sentence.")
    print("   it was told:", [t[:220] for t in [r for r in run.log() if r["kind"] == "user_message"][-1]["data"].get("preface", [])])


async def review(run: Run, repo: Path) -> None:
    await run.open(repo, model="haiku", effort="low", mode="auto")
    working = asyncio.create_task(run.when("Editing", "deck_working", 240))
    await run.turn(
        "Use DeepSeek V4.1 Flash through opencode for this and have GLM 5.3 review it. End your turn once it is at work. A module csvstats.py with a command line: `python csvstats.py FILE COLUMN` prints the mean of that column with "
        f"mean() from stats.py. Skip empty cells. When the file or the column is not there, or a cell is no number, say what is wrong and use exit code 2. With tests in test_csvstats.py. The check is `{CHECK}`."
    )
    await working
    await run.until(lambda: any(r["kind"] == "helper_review" for r in run.log()), 900)
    await run.when("GLM-5.3 (helper) working Reading", "deck_reviewing", 300)
    await run.reports()
    await run.picture("deck_reviewed")


async def main() -> None:
    what, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    before = hashes()
    async with Sandbox.launch(fake=False, offscreen=True, startup_timeout=60) as app:
        run = Run(app, out)
        repo = scratch(app.paths.root / "tally")
        await app.click("#btn-nav-deck")
        watching = asyncio.create_task(run.watch())
        try:
            await {"chat": chat, "setting": setting, "ends": ends, "review": review}[what](run, repo)
            await asyncio.sleep(5)
            print("\nprograms at the end, with the chat still open:", run.programs())
            run.check_the_deck()
        finally:
            watching.cancel()
            run.keep_logs()
        print(f"Claude ${run.cost():.2f}. Page errors: {app.errors()}")
    print("settings files unchanged:", before == hashes(), before)


if __name__ == "__main__":
    asyncio.run(main())
