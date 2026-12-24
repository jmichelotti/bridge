"""Which work in the background a chat still waits for after its turn (ON-039)."""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

WAIT_SECONDS = 3600.0
_LONGEST = 4000  # characters of a command that are looked at

# ---- commands that are made to stay: nobody waits for a dev server to end ----


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


# What only leads up to the program: "npx vite", "uv run uvicorn", "bash -c 'npm run dev'".
_BEFORE = _set("npx bunx uvx nohup time sudo exec winpty start call cross-env env bash sh zsh cmd powershell pwsh /c")
_BEFORE_WITH = {"uv": "run", "poetry": "run", "pipenv": "run", "pdm": "run", "hatch": "run", "npm": "exec", "pnpm": "exec dlx", "yarn": "exec dlx", "bun": "x"}
_TAKES_A_VALUE = _set("--with --package -p --python --prefix --filter --cwd -c -f --file --app -w --workspace")
_PYTHONS = _set("python python3 py")
_RUNS_A_FILE = _PYTHONS | _set("node deno bun tsx ts-node ruby php")
_MANAGERS = _set("npm pnpm yarn bun deno make just rake")  # they run a script by its name
_SCRIPT = re.compile(r"(?:dev|develop|start|serve|server|watch|preview)(?::([\w-]+))?")
_SCRIPT_ENDS = _set("build once test check install setup stop clean lint")  # "dev:build"
_ALWAYS = _set("uvicorn gunicorn hypercorn daphne nodemon live-server http-server serve browser-sync webpack-dev-server json-server http.server sphinx-autobuild redis-server mongod ngrok")
_WITH = {  # a program that stays when one of these words follows
    "next": "dev start", "nuxt": "dev preview", "astro": "dev preview", "remix": "dev", "gatsby": "develop serve", "expo": "start", "react-scripts": "start", "storybook": "dev", "wrangler": "dev",
    "ng": "serve", "webpack": "serve", "tsx": "watch", "cargo": "watch", "dotnet": "watch", "flask": "run", "fastapi": "dev run", "streamlit": "run", "jupyter": "lab notebook server", "mkdocs": "serve",
    "hugo": "server serve", "jekyll": "serve", "rails": "server s", "ollama": "serve", "caddy": "run", "php": "-s serve", "get-content": "-wait", "gc": "-wait",
}  # fmt: skip
_SHORT_WATCH = _set("tsc webpack rollup sass tailwindcss mocha")  # -w; for grep it means something else
_FOLLOWS = {"tail": "", "journalctl": "", "docker": "logs", "kubectl": "logs"}


def made_to_stay(command: str) -> bool:
    """Whether a command is a server or a watcher. When in doubt it is not: "done" while something still works is the worse mistake."""
    pieces = re.split(r"(&&|\|\|?|;|\n|(?<!>)&(?![\d>]))", command[:_LONGEST])
    stays = False
    for piece, then in zip(pieces[::2], [*pieces[1::2], ""]):
        words = [w.strip("\"'()") for w in piece.lower().split()]
        if stays and words and (words[0] == "head" or (words[0] == "grep" and any(re.match(r"-\w*m", w) for w in words))):
            stays = False  # "tail -f log | grep -m1 done" ends
        if then != "&" and _stays([w for w in words if w]):
            stays = True
    return stays


def _name(word: str) -> str:
    return re.sub(r"\.(?:exe|cmd|bat|ps1)$", "", re.split(r"[\\/]", word)[-1]) if word != "/c" else word


def _stays(words: list[str]) -> bool:
    while words:
        name = _name(words[0])
        if words[0].startswith("-"):
            words = words[2 if words[0] in _TAKES_A_VALUE and words[0] != "-c" else 1 :]
        elif re.match(r"\w+=", words[0]) or name in _BEFORE:
            words = words[1:]
        elif len(words) > 1 and words[1] in _BEFORE_WITH.get(name, "").split():
            words = words[2:]
        elif name in _PYTHONS and len(words) > 2 and words[1] == "-m":
            words = words[2:]
        else:
            break
    if not words:
        return False
    program, rest = _name(words[0]), words[1:]
    plain = [w for before, w in zip([program, *rest], rest) if not w.startswith("-") and before not in _TAKES_A_VALUE]
    if program == "gh":
        return False  # it watches until a run has ended
    if "--watch" in rest or "--watch=true" in rest or "--reload" in rest or (program in _SHORT_WATCH and "-w" in rest):
        return True
    if program in _MANAGERS:
        script = _SCRIPT.fullmatch(plain[1] if len(plain) > 1 and plain[0] in ("run", "run-script", "task") else plain[0] if plain else "")
        if script is not None and script.group(1) not in _SCRIPT_ENDS:
            return True
    if program in _FOLLOWS and (not _FOLLOWS[program] or _FOLLOWS[program] in plain):
        return "--follow" in rest or any(re.fullmatch(r"-\w*f", w) for w in rest)
    if program == "vite":
        return not {"build", "optimize"} & set(plain)
    if program == "docker-compose" or (program == "docker" and plain[:1] == ["compose"]):
        return "up" in plain and not {"-d", "--detach", "--wait"} & set(rest)
    if program in _RUNS_A_FILE and plain and re.fullmatch(r"(?:dev[-_]?)?serve(?:r)?\.\w+", _name(plain[0])):
        return True
    return program in _ALWAYS or "runserver" in plain or bool(set(_WITH.get(program, "").split()) & set(rest))


_DRIVER = re.compile(r"rt-codex\.py[\"']?\s")


def reviewer_of(command: str) -> dict[str, str] | None:
    """The round-table turn a command runs, or None when it runs none: it may only read or list the driver."""
    found = _DRIVER.search(command)
    if found is None:
        return None
    rest = command[found.end() :]
    given = {name: value for name, value in re.findall(r"--(thread|stage|role|model|participant)[=\s]+[\"']?([\w.\-]+)", rest)}
    return given if given.get("thread") and given.get("stage") else None


def waits_for(tasks: Iterable[dict[str, Any]], now: float) -> str:
    """What to say of a chat whose turn is over: "a command", "the reviewer", "2 subagents". "" when there is nothing to wait for."""
    sorts: list[str] = []
    for task in tasks:
        command = str(task.get("command") or "")
        if not task.get("background") or now - float(task.get("ts") or now) > WAIT_SECONDS or made_to_stay(command):
            continue
        sorts.append("subagent" if task.get("what") == "agent" else "reviewer" if reviewer_of(command) else "command")
    if not sorts:
        return ""
    if len(sorts) == 1:
        return "the reviewer" if sorts[0] == "reviewer" else f"a {sorts[0]}"
    return f"{len(sorts)} {sorts[0] if len(set(sorts)) == 1 else 'task'}s"
