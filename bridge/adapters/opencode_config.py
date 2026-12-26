"""Launch logic for opencode: argv, resolved config, ask-rule overlay, blueprint tools (ON-024).

Pure functions plus one async subprocess helper. Error messages are user-facing and never
include config contents, subprocess output or environment values.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from bridge import system
from bridge.foldershot import repository
from bridge.held_start import start_held

ASK_PATTERNS: dict[str, str] = {
    "git push*": "ask",
    "git merge*": "ask",
    "git rebase*": "ask",
    "git pull*": "ask",
    "git reset --hard*": "ask",
    "*--force*": "ask",
    "*--no-verify*": "ask",
    "git commit*--amend*": "ask",
    "powershell*": "ask",
    "pwsh*": "ask",
    "cmd *": "ask",
    "cmd.exe *": "ask",
    "*Remove-Item*": "ask",
}
if system.NAME == "linux":
    ASK_PATTERNS["sudo*"] = "ask"

TOOL_KEYS: tuple[str, ...] = (
    "read", "edit", "bash", "glob", "grep", "list",
    "webfetch", "websearch", "task", "todowrite", "skill",
)

CLAUDE_TOOL_TO_KEY: dict[str, str] = {
    "Read": "read",
    "Edit": "edit",
    "Write": "edit",
    "MultiEdit": "edit",
    "NotebookEdit": "edit",
    "Bash": "bash",
    "Glob": "glob",
    "Grep": "grep",
    "LS": "list",
    "WebFetch": "webfetch",
    "WebSearch": "websearch",
    "Task": "task",
    "Agent": "task",
    "TodoWrite": "todowrite",
    "Skill": "skill",
}

EDIT_GROUP: frozenset[str] = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
DEBUG_CONFIG_TIMEOUT: float = 15.0

# ---- helpers (ON-039): what a session gets that answers another chat ----

# Everything is off but this. The last rule that fits wins, so "*" comes first.
_NO_ENV = {
    "*.env": "deny", "*.env.*": "deny",
    # opencode compares without regard to case only on Windows.
    **({} if system.NAME == "windows" else {"*.ENV": "deny", "*.ENV.*": "deny"}),
    "*.env.example": "allow",
}
HELPER_RULES: dict[str, dict[str, Any]] = {
    "folder": {
        "*": "deny",
        "read": {"*": "allow", **_NO_ENV},
        "grep": "allow",
        "glob": "allow",
        "list": "allow",
    },
    "web": {"*": "deny", "websearch": "allow"},
    # opencode asks before each command, and Bridge answers by `bridge/worker_rules.py`. `edit` covers the tool `write` too (1.19.5).
    "work": {
        "*": "deny",
        "read": {"*": "allow", **_NO_ENV},
        "edit": {"*": "allow", **_NO_ENV, ".git/*": "deny", "*/.git/*": "deny"},
        "glob": "allow",
        "grep": "allow",
        "list": "allow",
        "todowrite": "allow",
        "bash": {"*": "ask"},
        "external_directory": "deny",
    },
}
HELPER_ON: dict[str, frozenset[str]] = {
    "folder": frozenset({"read", "grep", "glob", "list"}),
    "web": frozenset({"websearch"}),
    # Some models get `apply_patch` instead of `edit` and `write`. opencode asks the rules for `edit` about each file in a patch (1.19.5).
    "work": frozenset({"read", "grep", "glob", "list", "edit", "write", "apply_patch", "bash", "todowrite"}),
}
HELPER_NEEDS: dict[str, tuple[str, ...]] = {"folder": ("read",), "web": ("websearch",), "work": ("read", "edit", "bash")}
_OWN_OUTPUT = re.compile(r"[/\\]opencode[/\\]")  # opencode allows its folder of long outputs last, whatever it is given
# Nothing the folder brings along is loaded, and no CLAUDE.md or outside skill comes in. opencode needs them for its `debug`
# commands too: without them it installs a folder's plugins before it answers. They do not keep plugins out of a
# session's first turn (1.19.5), so `helper_plugins` looks for those.
HELPER_ENV: dict[str, str] = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_PURE": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
}
_LOOK_SECONDS = 4.0  # about 100,000 names on a cold disk


class ConfigError(Exception):
    """The open is refused; the message is user-facing and never config or env text."""


class BlueprintRefused(ConfigError):
    """A blueprint tool list cannot be represented exactly; names the item."""


@dataclass(frozen=True)
class LaunchConfig:
    content: dict[str, Any]
    notes: list[str]
    restricted: bool
    # A restricted session opened without a mode runs the agent Bridge checked;
    # the adapter sets this mode at open so that agent is the one that runs.
    open_mode: str | None = None


def opencode_exe(found: str) -> str:
    if found.lower().endswith((".cmd", ".bat")):
        exe = Path(found).parent / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        if exe.exists():
            return str(exe)
    return found


def resolve_opencode_argv(found: str) -> list[str]:
    return [opencode_exe(found), "acp"]


def debug_config_argv(exe: str) -> list[str]:
    return [exe, "debug", "config"]


def helper_mode(kind: str) -> str:
    """The agent a helper of this kind runs as. `plan` could not edit."""
    return "build" if kind == "work" else "plan"


def debug_agent_argv(exe: str, mode: str) -> list[str]:
    return [exe, "debug", "agent", mode]


async def read_resolved_config(
    argv: list[str],
    folder: Path,
    env: Mapping[str, str] | None = None,
    timeout: float = DEBUG_CONFIG_TIMEOUT,
    *,
    what: str = "config",
) -> dict[str, Any]:
    """What ``opencode debug config`` prints, or another of its debug commands named by ``what``."""
    try:
        job = system.harness_job()
    except OSError as exc:  # its text says what was not started, and why
        raise ConfigError(str(exc)) from None
    try:
        try:
            proc = await start_held(
                job,
                argv,
                cwd=str(folder),
                env=dict(env) if env is not None else None,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError:
            raise ConfigError(f"opencode debug {what} could not be started") from None
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except BaseException as exc:
            if job is not None:
                job.close()  # also what else has its pipes, which would keep wait() waiting
            else:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.wait()
            if isinstance(exc, asyncio.TimeoutError):
                raise ConfigError(f"opencode debug {what} timed out after {timeout:g} s") from None
            raise
    finally:
        if job is not None:
            job.close()
    if proc.returncode != 0:
        raise ConfigError(f"opencode debug {what} failed (exit {proc.returncode})")
    text = stdout.decode("utf-8", errors="replace")
    start = text.find("{")
    value: Any = None
    if start >= 0:
        try:
            value, _ = json.JSONDecoder().raw_decode(text, start)
        except ValueError:
            value = None
    if not isinstance(value, dict):
        raise ConfigError(f"opencode debug {what} did not print a JSON object")
    return value


def _bash_with_asks(base_allow: bool) -> dict[str, Any]:
    return {"*": "allow", **ASK_PATTERNS} if base_allow else dict(ASK_PATTERNS)


def ask_overlay(resolved: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    p = resolved.get("permission")
    if p is None:
        return _bash_with_asks(False), None
    if p == "allow":
        return _bash_with_asks(True), None
    if isinstance(p, dict) and not any(("*" in k or "?" in k) for k in p):
        if "bash" not in p:
            return _bash_with_asks(False), None
        if p["bash"] == "allow":
            return _bash_with_asks(True), None
    return None, "ask rules not added: your opencode permission rules govern shell commands"


def map_blueprint_tools(tools: list[str], resolved: dict[str, Any]) -> dict[str, str]:
    servers = list((resolved.get("mcp") or {}).keys())
    allowed: set[str] = set()
    for name in tools:
        if name in CLAUDE_TOOL_TO_KEY:
            allowed.add(CLAUDE_TOOL_TO_KEY[name])
        elif name.startswith("mcp__"):
            rest = name[len("mcp__"):]
            if rest in servers:
                allowed.add(f"{rest}_*")
            elif rest.endswith("__*") and rest[:-3] in servers:
                allowed.add(f"{rest[:-3]}_*")
            elif any(rest.startswith(f"{s}__") for s in servers):
                server = next(s for s in servers if rest.startswith(f"{s}__"))
                raise BlueprintRefused(
                    f"'{name}' cannot be listed alone; list mcp__{server} to allow the whole server"
                )
            else:
                raise BlueprintRefused(
                    f"'{name}' names an MCP server that is not in your opencode config"
                )
        else:
            raise BlueprintRefused(f"'{name}' has no opencode equivalent; remove it from the tool list")
    listed_edit = EDIT_GROUP & set(tools)
    if listed_edit and listed_edit != EDIT_GROUP:
        missing = sorted(EDIT_GROUP - listed_edit)
        raise BlueprintRefused(
            f"'{sorted(listed_edit)[0]}' needs the whole edit group: list all of Edit, Write, "
            f"MultiEdit, NotebookEdit, or none (missing {', '.join(missing)})"
        )
    keys = [*TOOL_KEYS, *(f"{s}_*" for s in servers)]
    return {k: "deny" for k in keys if k not in allowed}


def mode_refusal(resolved: dict[str, Any], mode: str) -> str | None:
    agent = (resolved.get("agent") or {}).get(mode)
    if not isinstance(agent, dict):
        return f"mode '{mode}' has no agent in your opencode config"
    for key in ("permission", "tools"):
        if key in agent:
            v = agent[key]
            if not isinstance(v, dict) or v:
                return f"mode '{mode}' has its own permission or tool rules"
    return None


def write_instructions_file(data_dir: Path, text: str) -> Path:
    data = text.encode("utf-8")
    folder = Path(data_dir) / "opencode" / "instructions"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{hashlib.sha256(data).hexdigest()}.md"
    # Same hash, same content: leave it alone. Replacing it can fail on Windows while
    # opencode or antivirus holds the file open.
    try:
        if path.read_bytes() == data:
            return path
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def helper_plugins(folder: Path) -> list[Path]:
    """Plugins in the folder or above it, which opencode would run in a helper with its first message."""
    found: list[Path] = []
    for place in (folder, *folder.parents):
        own = place / ".opencode"
        found += [d for d in (own / "plugin", own / "plugins") if d.is_dir() and any(d.iterdir())]
        for config in (where / name for where in (place, own) for name in ("opencode.json", "opencode.jsonc")):
            if config.is_file() and "plugin" in config.read_text(encoding="utf-8", errors="replace"):
                found.append(config)
    return found


async def env_in_reach(folder: Path) -> bool:
    """Whether opencode's search by content could print a ``.env`` file.

    Its `include` finds what git ignores too, and from a subfolder it reaches the whole repository (both seen with 1.19.5). Where Bridge
    cannot tell, the answer is yes.
    """
    until = time.monotonic() + _LOOK_SECONDS
    tops = {repository(Path(place)) for place in (os.path.abspath(folder), os.path.realpath(folder))}  # the folder may be a link
    return any(await asyncio.gather(*(asyncio.to_thread(_env_below, top, until) for top in tops)))


def _env_below(top: Path, until: float) -> bool:
    left = [str(top)]
    while left:
        if time.monotonic() > until:
            return True
        try:
            with os.scandir(left.pop()) as entries:
                for entry in entries:
                    name = entry.name.lower()
                    if (name.endswith(".env") or ".env." in name) and not name.endswith(".env.example"):
                        return True
                    # opencode refuses to go where a link leads out, and what lies inside is looked through anyway
                    if name != ".git" and entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                        left.append(entry.path)
        except PermissionError:
            continue  # opencode runs as the same user
        except OSError:
            return True
    return False


def _denied(own: Any, tool: str) -> list[str]:
    """The patterns that the operator's own rules deny to a tool, or ["*"] when they turn it off."""
    rules: list[tuple[str, Any]] = []
    for name, value in ({"*": own} if isinstance(own, str) else own if isinstance(own, dict) else {}).items():
        if fnmatchcase(tool, name):
            rules += value.items() if isinstance(value, dict) else [("*", value)]
    general = max((n for n, (pattern, _action) in enumerate(rules) if pattern == "*"), default=-1)
    # The last rule that fits wins. `debug config` prints "***" for what looks like a secret by its name.
    return [pattern for pattern, action in rules[max(general, 0) :] if action not in ("allow", "ask")]


def build_helper_config(
    resolved: dict[str, Any],
    kind: str,
    *,
    search: bool,
    instructions_path: Path | None,
    inherited: str | None,
    opencode_permission_set: bool,
) -> LaunchConfig:
    """The launch of a helper of this kind, or a refusal when something in place could widen it."""
    cannot = "opencode cannot be held to a helper's limits here: "
    if opencode_permission_set:
        raise ConfigError(f"{cannot}OPENCODE_PERMISSION is set in Bridge's environment")
    if inherited is not None:
        raise ConfigError(f"{cannot}OPENCODE_CONFIG_CONTENT is set in Bridge's environment")
    if resolved.get("plugin"):
        raise ConfigError(f"{cannot}opencode plugins are configured")
    mode = helper_mode(kind)  # `build` or `plan`, which opencode has also where no configuration names them (1.19.5)
    reason = mode_refusal(resolved, mode) if mode in (resolved.get("agent") or {}) else None
    if reason:
        raise ConfigError(f"{cannot}{reason}")

    rules, notes = dict(HELPER_RULES[kind]), []
    if not search and rules.pop("grep", None):
        notes.append("search by content is off for a helper: opencode's search would show the .env files in this repository, or Bridge could not look through all of it")
    for tool, value in list(rules.items()):
        denied = _denied(resolved.get("permission"), tool) if tool not in ("*", "external_directory") else []
        if denied[:1] != ["*"]:
            rules[tool] = {**(value if isinstance(value, dict) else {"*": value}), **dict.fromkeys(denied, "deny")} if denied else value
        elif tool in HELPER_NEEDS[kind]:
            raise ConfigError(f"{cannot}your opencode configuration turns `{tool}` off")
        else:
            del rules[tool]
    content: dict[str, Any] = {
        # On the agent, where they come after the operator's own. At the top they are merged into those key by key, and a `bash` of
        # theirs either stood before `*` and was lost, or let commands through that Bridge was never asked about.
        "agent": {mode: {"permission": rules}},
        "mcp": {name: {"enabled": False} for name in resolved.get("mcp") or {}},
        # No language servers or formatters run, and no copies of the folder are kept.
        "lsp": False,
        "formatter": False,
        "snapshot": False,
        "share": "disabled",
    }
    if kind == "work":
        content["experimental"] = {"continue_loop_on_deny": True}  # else opencode ends the turn at the first refusal
    if instructions_path is not None:
        content["instructions"] = [str(instructions_path)]
    return LaunchConfig(content=content, notes=notes, restricted=True, open_mode=mode)


_Rule = tuple[str, str, str]  # tool, pattern, action


def _in_order(rules: dict[str, Any]) -> list[_Rule]:
    return [(tool, pattern, str(action)) for tool, value in rules.items() for pattern, action in (value if isinstance(value, dict) else {"*": value}).items()]


def _in_force(rules: list[_Rule], kind: str) -> list[_Rule]:
    """The rules that count: from the last that denies everything on. Without opencode's own, and without a denial that only narrows more."""
    start = max((n for n, rule in enumerate(rules) if rule == ("*", "*", "deny")), default=len(rules))
    ours = set(_in_order(HELPER_RULES[kind]))
    return [r for r in rules[start:] if (r in ours if r[2] == "deny" else r[0] != "external_directory" or not _OWN_OUTPUT.search(r[1]))]


def helper_agent_problem(agent: dict[str, Any], kind: str, rules: dict[str, Any]) -> str | None:
    """What is wrong with what ``opencode debug agent`` says about a helper of this kind that was given these rules."""
    tools, listed = agent.get("tools"), agent.get("permission")
    if not isinstance(tools, dict) or not tools:
        return "it did not say which tools it has"
    on = {str(name) for name, is_on in tools.items() if is_on is not False}
    if extra := sorted(on - HELPER_ON[kind]):
        return f"it would also have {', '.join(extra)}"
    if missing := [name for name in HELPER_NEEDS[kind] if name not in on and not (name == "edit" and "apply_patch" in on)]:
        return f"it would have no {' and no '.join(missing)}"
    understood = [(str(r.get("permission")), str(r.get("pattern")), str(r.get("action"))) for r in listed if isinstance(r, dict)] if isinstance(listed, list) else []
    return None if _in_force(understood, kind) == _in_force(_in_order(rules), kind) else "its rules are not those that Bridge gave it"


def build_launch_config(
    resolved: dict[str, Any],
    *,
    mode: str | None,
    instructions_path: Path | None,
    tools: list[str] | None,
    inherited: str | None,
    opencode_permission_set: bool,
) -> LaunchConfig:
    content: dict[str, Any] = {}
    if inherited is not None:
        try:
            parsed = json.loads(inherited)
        except ValueError:
            raise ConfigError("OPENCODE_CONFIG_CONTENT in Bridge's environment is not valid JSON") from None
        if not isinstance(parsed, dict):
            raise ConfigError("OPENCODE_CONFIG_CONTENT in Bridge's environment is not a JSON object")
        content = parsed
    notes: list[str] = []

    if instructions_path is not None:
        existing = content.get("instructions")
        if existing is None:
            existing_list: list[Any] = []
        elif isinstance(existing, list):
            existing_list = list(existing)
        else:
            existing_list = [existing]
        content["instructions"] = [*existing_list, str(instructions_path)]

    deny: dict[str, str] = {}
    open_mode: str | None = None
    if tools:
        if opencode_permission_set:
            raise BlueprintRefused("a tool list cannot be applied because OPENCODE_PERMISSION is set")
        if resolved.get("plugin"):
            raise BlueprintRefused("a tool list cannot be applied because opencode plugins are configured")
        checked = mode
        if not checked:
            default_agent = resolved.get("default_agent")
            if default_agent is not None and not isinstance(default_agent, str):
                raise BlueprintRefused(
                    "a tool list cannot be applied: default_agent in your opencode config is not a name"
                )
            checked = default_agent or "build"
            open_mode = checked
        reason = mode_refusal(resolved, checked)
        if reason:
            raise BlueprintRefused(f"a tool list cannot be applied: {reason}")
        deny = map_blueprint_tools(tools, resolved)
        if "permission" in content and not isinstance(content["permission"], dict):
            raise BlueprintRefused("OPENCODE_CONFIG_CONTENT already sets permission")
        perm = content.setdefault("permission", {})
        for key in deny:
            if key in perm:
                raise BlueprintRefused(f"OPENCODE_CONFIG_CONTENT already sets permission '{key}'")
        perm.update(deny)

    if "bash" not in deny:
        perm = content.get("permission")
        if perm is not None and not isinstance(perm, dict):
            notes.append("ask rules not added: OPENCODE_CONFIG_CONTENT sets a permission value that cannot be merged")
        elif isinstance(perm, dict) and "bash" in perm:
            notes.append("ask rules not added: OPENCODE_CONFIG_CONTENT already sets permission 'bash'")
        else:
            overlay, note = ask_overlay(resolved)
            if note:
                notes.append(note)
            if overlay is not None:
                content.setdefault("permission", {})["bash"] = overlay
    return LaunchConfig(content=content, notes=notes, restricted=bool(tools), open_mode=open_mode)
