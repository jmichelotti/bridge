"""Launch logic for opencode: argv, resolved config, ask-rule overlay, blueprint tools (ON-024).

Pure functions plus one async subprocess helper. Error messages are user-facing and never
include config contents, subprocess output or environment values.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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


async def read_resolved_config(
    argv: list[str],
    folder: Path,
    env: Mapping[str, str] | None = None,
    timeout: float = DEBUG_CONFIG_TIMEOUT,
) -> dict[str, Any]:
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(folder),
            env=dict(env) if env is not None else None,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags,
        )
    except OSError:
        raise ConfigError("opencode debug config could not be started") from None
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise ConfigError(f"opencode debug config timed out after {timeout:g} s") from None
    except BaseException:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise
    if proc.returncode != 0:
        raise ConfigError(f"opencode debug config failed (exit {proc.returncode})")
    text = stdout.decode("utf-8", errors="replace")
    start = text.find("{")
    value: Any = None
    if start >= 0:
        try:
            value, _ = json.JSONDecoder().raw_decode(text, start)
        except ValueError:
            value = None
    if not isinstance(value, dict):
        raise ConfigError("opencode debug config did not print a JSON object")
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
