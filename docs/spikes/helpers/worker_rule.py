"""May a worker run this shell command? A prototype of the rule, and what it would have said to real ones (ON-039).

    uv run python docs/spikes/helpers/worker_rule.py

It goes by patterns over the whole text. The real one (`bridge/worker_rules.py`, once it is built) takes a command apart first.
`worker-commands.jsonl` holds what DeepSeek V4.1 Flash and GLM 5.3 ran in nine pieces of real work on this repository, up to 3,000 characters each, with neutral paths.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

START = r"(?:^|[\s;&|(\"'])"
GIT = r"\bgit(?:\.exe)?(?:\s+(?:-[cC]\s*\S+|--?[\w-]+(?:=\S+)?))*\s+"
READS = r"(?:status|diff|log|show|blame|grep|ls-files|ls-tree|rev-parse|rev-list|merge-base|cat-file|check-ignore|check-attr|describe|shortlog|apply|stash\s+(?:list|show)|config\s+(?:--get|--list|-l)|remote\s+-v|branch\s*(?:$|[|;&]|-a|--show-current|--list)|tag\s*(?:$|[|;&]|-l|--list))"
RULES = [
    ("git", START + GIT + rf"(?!{READS})[a-z][\w-]*(?=\s|$|[;&|\"'])"),
    ("another shell", r"(?:^|[\n;&|(]\s*)(?:powershell|pwsh|cmd)(?:\.exe)?(?=\s)"),
    ("beyond this folder", r"(?:^|[\n;&|(]\s*)(?:env\s+\S+=\S+\s+)?(?:ssh|scp|sftp|rsync|telnet|nc|ftp|gh|docker|kubectl|tailscale|claude|codex|vibe|opencode|agy|reg|schtasks|sc|net|taskkill|pkill|killall|shutdown|runas|sudo|start|explorer)(?:\.exe|\.cmd)?(?=\s|$)"),
    ("the network", r"(?:^|[\n;&|(]\s*)(?:curl|wget)\s+(?!--version)|\bimport\s+(?:requests|urllib|httpx|aiohttp|socket|smtplib|ftplib|paramiko)\b"),
    ("packages", r"(?:^|[\n;&|(]\s*)(?:(?:python\d?|py)\s+-m\s+)?(?:pip3?|npm|pnpm|yarn|bun|uv|uv\s+pip|cargo|winget|choco|scoop)\s+(?:install|add|i|ci|publish|remove|uninstall|tool)\b|(?:^|[\n;&|(]\s*)(?:npx|uvx)\s"),
    ("deletes", r"(?:^|[\n;&|(]\s*)(?:rm\s+(?:-\w*[rR]\w*|--recursive|[^;&|\n]*\*)|rmdir\b|del\s|rd\s)|\bfind\b[^;&|\n]*\s-(?:delete|exec\s+rm)|xargs\s+(?:-\S+\s+)*rm\b|\b(?:rmtree|os\.remove|os\.unlink|\.unlink\(|rmSync|winreg|ctypes)\b"),
    ("secrets", r"(?:^|[\s\"'/\\=(*\w])\.env(?:\.(?!example)\w+)?(?![\w.])|(?:^|[\n;&|(]\s*)(?:(?:env|export\s+-p|set)\s*(?:$|[;>|\n])|printenv\b)"),
    ("the .git folder", r"(?:^|[\s\"'/\\=>])\.git[/\\]"),
]
AWAY = r"(?:[A-Za-z]:[\\/]|/[a-z]/|~[\\/]|~(?=\s|$)|\$HOME|\$\{?USERPROFILE\}?|%\w+%|(?:\.\.[\\/])+|\.\.(?=\s|$))"  # how a path begins that may lead out
QUOTED = re.compile(rf"(['\"])({AWAY}[^'\"\n]*)\1")
PLAIN = re.compile(rf"{AWAY}(?:\\ |[^\s\"'`;|&<>)])*")


def _real(path: str) -> str:
    return os.path.normcase(os.path.realpath(path))


def _leads_out(path: str, root: str) -> bool:
    if path.startswith(("~", "$", "%")):
        return True
    full = _real(os.path.join(root, re.sub(r"^/([a-z])/", r"\1:/", path.replace("\\ ", " "))))
    # opencode tells its models to use a folder of its own for temporary files
    return not any(full == top or full.startswith(top + os.sep) for top in (_real(root), _real(os.path.join(tempfile.gettempdir(), "opencode"))))


def judge(command: str, root: str, *, secrets_near: bool = False) -> str | None:
    """None when a worker may run it, else why not. ``secrets_near``: a `.env` file lies in the repository."""
    for why, pattern in RULES:
        if re.search(pattern, command):
            return why
    if secrets_near and re.search(r"(?:^|[\n;&|(]\s*)grep\s(?:[^;&|\n]*\s)?-\w*[rR]", command) and "--include" not in command:
        return "secrets"
    text = re.sub(r"https?://\S+", " ", command)
    paths = [found[1] for found in QUOTED.findall(text)] + PLAIN.findall(QUOTED.sub(" ", text))
    return "outside" if any(_leads_out(p, root) for p in paths) else None


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    rows = [json.loads(line) for line in Path(__file__).with_name("worker-commands.jsonl").read_text(encoding="utf-8").splitlines()]
    found = Counter()
    for row in rows:
        why = judge(row["command"], "C:/scratch/bridge")
        found[why] += 1
        if why:
            print(f"- {why}: {row['command'][:140]!r}")
    print(f"{found.pop(None)} of {len(rows)} may run; refused: {dict(found)}")
