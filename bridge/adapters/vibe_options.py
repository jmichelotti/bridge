"""What Bridge gives Mistral Vibe: modes, environment, mode files, trust, tool limits and input (ON-037).

Vibe's ``VIBE_*`` variables outrank its config files, the operator's and a repo's alike, so the limits here hold from
the first moment without Bridge touching a file of Vibe's.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import secrets
import tempfile
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any

from bridge import system

# auto-approve and smart-approve are left out on purpose.
MODES: dict[str, str] = {"accept-edits": "Accept edits", "ask": "Ask first", "read-only": "Read-only"}
DEFAULT_MODE = "accept-edits"
# Names other harnesses use, so a blueprint can move over. Vibe has no plan mode; read-only is no looser.
_MODE_ALIASES = {"acceptEdits": "accept-edits", "default": "accept-edits", "auto": "accept-edits", "plan": "read-only"}

_SHELLS = ("bash", "git_bash", "powershell")
_FILE_TOOLS = ("write_file", "edit")
_SSH = ("ssh", "ssh.exe")

# Vibe 3.1.0's own default lists. Bridge always sends a list, because without one a trusted repo's would apply.
_DEFAULT_ALLOWLIST = """
cd|echo|git diff|git log|git status|tree|whoami|basename|cat|comm|cut|date|diff|dirname|du|file|find|fmt|fold|grep|head|join|less|ls|md5sum|more
|nl|od|paste|pwd|readlink|sha1sum|sha256sum|shasum|sort|stat|sum|tac|tail|tr|uname|uniq|wc|which
""".replace("\n", "").split("|")
_SENSITIVE = ["**/.env", "**/.env.*", "**/.env~", "**/.envrc", "**/.envrc.*", "**/.envrc~"]
# What a repo can set Vibe up with: a hook in there runs without asking the next time Vibe starts. Vibe's patterns do not
# reach into subfolders, so there is one for each level. Windows drops what follows the name here: ".vibe./x" makes ".vibe/x".
SETTINGS_FOLDERS = (".vibe", ".agents")
_SETTINGS_PATTERNS = [
    f"**/{folder}{ending}{'/*' * depth}" for folder in SETTINGS_FOLDERS for ending in ("", "[. :]*") for depth in range(1, 7)
]


def normalise_mode(name: str | None) -> str:
    """Bridge's mode for a name that may be another harness's. Raises ValueError for any other name."""
    if not name:
        return DEFAULT_MODE
    mode = _MODE_ALIASES.get(name, name)
    if mode not in MODES:
        raise ValueError(f"Mistral Vibe has no mode {name!r} in Bridge. Choose one of: {', '.join(MODES)}.")
    return mode


# ---- the operator's own settings (read only) ----


def vibe_home() -> Path:
    home = os.environ.get("VIBE_HOME")
    return Path(home).expanduser() if home else Path.home() / ".vibe"


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ValueError(f"Bridge could not read {path.name} in Vibe's folder, so it cannot tell what Vibe may do without asking: {exc}") from exc


def read_user_config(home: Path) -> dict[str, Any]:
    env_file = home / ".env"
    try:
        text = env_file.read_text(encoding="utf-8", errors="replace") if env_file.exists() else ""
    except OSError as exc:
        raise ValueError(f"Bridge could not read the .env file in Vibe's folder, so it cannot tell what Vibe may do without asking: {exc}") from exc
    if re.search(r"^(?!\s*#).*VIBE_TOOLS", text, re.IGNORECASE | re.MULTILINE):
        # Vibe adds these to its environment by itself, where they would win over Bridge's limits.
        raise ValueError("The .env file in Vibe's folder sets VIBE_TOOLS, which Bridge cannot combine with its own limits. Move those settings to Vibe's config.toml.")
    return _read_toml(home / "config.toml")


def config_servers(config: dict[str, Any]) -> list[str]:
    """The names of the MCP servers the operator set up in Vibe."""
    servers = config.get("mcp_servers")
    return [str(s["name"]) for s in servers if isinstance(s, dict) and s.get("name")] if isinstance(servers, list) else []


# ---- blueprint tool limits ----

_BUILTIN: dict[str, tuple[str, ...]] = {
    "Read": ("read_file",),
    "Bash": _SHELLS,
    "Edit": ("edit",),
    "Write": ("write_file",),
    "TodoWrite": ("todo",),
    "AskUserQuestion": ("ask_user_question",),
    "Skill": ("skill",),
    "WebSearch": ("web_search", "connector_web_search_*"),
    "WebFetch": ("web_fetch",),
}
# Covered by another tool, which must then be in the list too.
_NEEDS = {"MultiEdit": "Edit", "NotebookEdit": "Edit", "Grep": "Bash", "Glob": "Bash", "LS": "Bash"}
_AGENT_TOOLS = ("Task", "Agent")
_OTHER_TOOLS = ("grep", "task", "cron", "run_typescript", "search_tool_functions")  # Vibe has these too, and a list cannot name them
_WEB_TOOLS = ("WebSearch", "WebFetch")
_NOTHING = "bridge-allows-nothing"  # to Vibe an empty list means no limit


@dataclass(frozen=True)
class ToolLimits:
    """``enabled`` goes to Vibe as ``enabledTools``; the rest has switches of its own."""

    enabled: list[str]
    subagents: bool
    connectors: bool
    mcp: bool
    skills: bool
    settings: dict[str, dict[str, Any]] = field(default_factory=dict)  # of its tools, over the operator's own


NOTHING = ToolLimits([_NOTHING], subagents=False, connectors=False, mcp=False, skills=False)

# Vibe compares as the system does, and on Linux a file in capitals is one of its own.
_ENV_NAMES = (".env", ".envrc") if system.NAME == "windows" else (".env", ".envrc", ".[eE][nN][vV]", ".[eE][nN][vV][rR][cC]")

# How a helper reads: in its folder and nowhere else, whatever the operator allows their own chats, and no `.env` files. Vibe's own
# patterns for those know only `.env` and `.env.*`, and ask. These refuse, and Vibe tells the model why.
_HELPER_READS = {
    "permission": "always",
    "allowlist": [],
    "denylist": [f"*{name}{ending}" for name in _ENV_NAMES for ending in ("", ".*", "~", "[ :]*")],
    "outside_workdir": "deny",
}
# What a helper gets (ON-039). Exact names: the search connector also has an `open_url`, which stays off.
HELPER_LIMITS: dict[str, ToolLimits] = {
    "folder": ToolLimits(["read_file"], subagents=False, connectors=False, mcp=False, skills=False, settings={"read_file": _HELPER_READS}),
    "web": ToolLimits(["web_search", "connector_web_search_web_search"], subagents=False, connectors=True, mcp=False, skills=False),
}
HELPER_MODE = "read-only"
# What `runtime/read` lists then. It never shows a connector's tools.
_HELPER_TOOL = {"folder": "read_file", "web": "web_search"}


def helper_hooks(folder: Path, home: Path) -> list[Path]:
    """Hooks and plugins Vibe could run in a helper, in the folder, above it and in Vibe's own settings."""
    places = dict.fromkeys([home, *(place / ".vibe" for place in (folder, *folder.parents))])
    found = [place / "hooks.toml" for place in places if (place / "hooks.toml").exists()]
    return found + [place / "plugins" for place in places if (place / "plugins").is_dir() and any((place / "plugins").iterdir())]


def helper_problem(runtime: dict[str, Any], kind: str) -> str | None:
    """What keeps an opened session from being a helper of this kind."""
    tools = runtime.get("tools")
    names = [t.get("name") if isinstance(t, dict) else None for t in tools] if isinstance(tools, list) else []
    if not names or not all(isinstance(n, str) for n in names):
        return "it did not say which tools it has"
    extra = sorted({str(n) for n in names} - {_HELPER_TOOL[kind]})
    if extra:
        return f"it would also have {', '.join(extra)}"
    hooks = runtime.get("hooksCount")
    if hooks != 0:
        return "it did not say whether it has hooks" if hooks is None else f"it would run hooks ({hooks})"
    return None


def _parse_mcp(entry: str, servers: list[str]) -> tuple[str, str | None]:
    """``mcp__server`` or ``mcp__server__tool`` as the server and the tool (None: all of them)."""
    rest = entry.removeprefix("mcp__")
    whole = rest.removesuffix("__*")
    by_name = {s.lower(): s for s in servers}
    if whole.lower() in by_name:
        return by_name[whole.lower()], None
    for server in sorted(servers, key=len, reverse=True):
        tool = rest[len(server) + 2 :]
        if rest.lower().startswith(f"{server.lower()}__") and re.fullmatch(r"[\w-]+", tool):
            return server, tool
    raise ValueError(f"Vibe has no MCP server for {entry!r}. Remove it from this blueprint's tools, or add the server to Vibe.")


def mcp_conflict(entries: list[str], servers: list[str]) -> str | None:
    """Two servers whose tools Vibe cannot tell apart under this list, as a message.

    Vibe checks one flat name, ``<server>_<tool>``, so ``files`` with a tool ``two_peek`` and ``files_two`` with ``peek`` look
    the same to it.
    """
    grants = [_parse_mcp(e, servers) for e in entries if e.startswith("mcp__")]
    if not grants:
        return None  # MCP is off
    own = {name for names in _BUILTIN.values() for name in names} | set(_OTHER_TOOLS)
    listed = {name for e in entries for name in _BUILTIN.get(e, ())}
    for server, tool in grants:
        pattern = f"{server}_{tool or '*'}".lower()
        clash = next((name for name in sorted(own - listed) if fnmatch.fnmatchcase(name, pattern)), None)
        if clash:
            return (
                f"Vibe cannot tell the tools of {server!r} and its own {clash!r} apart by name, so this blueprint's tool list cannot be kept. "
                "Rename the server in Vibe, or change the list."
            )
    whole = {server.lower() for server, tool in grants if tool is None}
    others = [s for s in servers if s.lower() not in whole]
    builtin = [("", name) for e in entries for name in _BUILTIN.get(e, ())]
    for server, tool in [*grants, *builtin]:
        for other in others:
            if other == server:
                continue
            theirs = f"{other}_".lower()
            ours = f"{server}_{tool or ''}".lower() if server else str(tool)
            if ours.startswith(theirs) or (tool is None and theirs.startswith(ours)):
                return (
                    f"Vibe cannot tell the tools of {server or tool!r} and {other!r} apart by name, so this blueprint's tool list cannot be "
                    "kept. Rename one of the two servers in Vibe, or change the list."
                )
    return None


def tool_limits(tools: list[str], mcp_servers: list[str]) -> ToolLimits:
    """Vibe's version of a Claude tool allowlist. Raises ValueError when it cannot be enforced."""
    listed = set(tools)
    missing = [t for t in _WEB_TOOLS if t not in listed]
    if len(missing) == 1:
        raise ValueError(f"Vibe's web search opens pages too. List both WebSearch and WebFetch, or neither (missing: {missing[0]}).")
    enabled: list[str] = []
    for tool in tools:
        if tool in _BUILTIN:
            enabled += _BUILTIN[tool]
        elif tool in _AGENT_TOOLS:
            continue
        elif tool in _NEEDS:
            if _NEEDS[tool] not in listed:
                raise ValueError(f"Vibe does {tool} through {_NEEDS[tool]}. Add {_NEEDS[tool]} to this blueprint's tools, or remove {tool}.")
        elif tool.startswith("mcp__"):
            server, one = _parse_mcp(tool, mcp_servers)
            if not re.fullmatch(r"[\w-]+", server):
                raise ValueError(f"Bridge cannot limit the MCP server {server!r} by name. Remove it from this blueprint's tools.")
            enabled.append(f"{server}_{one or '*'}")
        else:
            raise ValueError(f"Vibe has no tool like {tool!r}. Remove it from this blueprint's tools.")
    conflict = mcp_conflict(tools, mcp_servers)
    if conflict:
        raise ValueError(conflict)
    return ToolLimits(
        list(dict.fromkeys(enabled)) or [_NOTHING],
        subagents=bool(listed.intersection(_AGENT_TOOLS)),
        connectors=not missing,
        mcp=any(t.startswith("mcp__") for t in tools),
        skills="Skill" in listed,
    )


# ---- environment ----


def _runs_ssh(entry: str) -> bool:
    """Whether an allowlist entry would let an ``ssh`` command run without asking."""
    if entry.startswith("vibe-path:"):  # allows a path, not a command
        return False
    text = entry.strip()
    quoted = re.match(r"""(["'])(.*?)\1""", text)
    first = quoted[2] if quoted else text.split(None, 1)[0] if text else ""
    name = PureWindowsPath(first).name.lower()
    return any(fnmatch.fnmatchcase(ssh, name) for ssh in _SSH)


def _tool_settings(value: Any) -> dict[str, dict[str, Any]]:
    return {str(k): dict(v) for k, v in value.items() if isinstance(v, dict)} if isinstance(value, dict) else {}


def _json_env(env: Mapping[str, str], name: str) -> Any:
    try:
        return json.loads(env.get(name) or "null")
    except ValueError:
        return None


def _vibe_vars(base: Mapping[str, str]) -> dict[str, str]:
    return {k.upper(): v for k, v in base.items() if k.upper().startswith("VIBE_")}


def _given_tools(env: Mapping[str, str]) -> dict[str, dict[str, Any]]:
    """The tool settings in Bridge's own environment: ``VIBE_TOOLS``, and ``VIBE_TOOLS__X__Y`` on top of it, as Vibe reads them.

    Where two of them disagree about a tool, a ``never`` wins.
    """
    tools = _tool_settings(_json_env(env, "VIBE_TOOLS"))
    never = {name for name, tool in tools.items() if tool.get("permission") == "never"}
    for key, text in env.items():
        name, *path = key.lower().split("__")
        if name != "vibe_tools" or not path or not text:
            continue
        try:
            value = json.loads(text)
        except ValueError:
            value = text
        at = tools.setdefault(path[0], {})
        if len(path) == 1:
            at |= value if isinstance(value, dict) else {}
        else:
            for part in path[1:-1]:
                at[part] = at = dict(at[part]) if isinstance(at.get(part), dict) else {}
            at[path[-1]] = value
        if tools[path[0]].get("permission") == "never":
            never.add(path[0])
    for name in never:
        tools[name]["permission"] = "never"
    return tools


def forbidden_file_tools(config: dict[str, Any], base: Mapping[str, str]) -> set[str]:
    """The file tools the operator set to ``never``, which no mode may lift."""
    places = (_tool_settings(config.get("tools")), _given_tools(_vibe_vars(base)))
    return {name for name in _FILE_TOOLS for tools in places if tools.get(name, {}).get("permission") == "never"}


def session_env(config: dict[str, Any], base: Mapping[str, str], agents_dir: Path, limits: ToolLimits | None) -> dict[str, str]:
    """Bridge's environment (``base``) with the limits every Vibe session gets."""
    off = ["ENABLE_AUTO_APPROVE", "BYPASS_TOOL_PERMISSIONS", "ENABLE_BACKGROUND_PROCESSES"]
    if limits is not None:
        switches = {"ENABLE_SUBAGENTS": limits.subagents, "ENABLE_CONNECTORS": limits.connectors, "ENABLE_MCP": limits.mcp}
        off += [name for name, wanted in switches.items() if not wanted]

    # Vibe ignores case in these names and lets VIBE_TOOLS__X__Y change one part, so clear every spelling first.
    ours = {f"VIBE_{name}" for name in off} | {"VIBE_TOOLS", "VIBE_AGENT_PATHS"}
    upper = _vibe_vars(base)
    env = {k: v for k, v in base.items() if k.upper() not in ours and not k.upper().startswith("VIBE_TOOLS__")}
    env |= {f"VIBE_{name}": "false" for name in off}

    own, given = _tool_settings(config.get("tools")), _given_tools(upper)
    tools = dict(given)
    for name in (*_SHELLS, *_FILE_TOOLS):
        mine, set_here = own.get(name, {}), given.get(name, {})
        never = "never" in (mine.get("permission"), set_here.get("permission"))
        entry = {**set_here, "permission": "never" if never else "ask"}
        if name in _SHELLS:
            allowed = set_here.get("allowlist", mine.get("allowlist"))
            if not isinstance(allowed, list):
                allowed = [] if name == "powershell" else _DEFAULT_ALLOWLIST
            entry["allowlist"] = [a for a in allowed if isinstance(a, str) and not _runs_ssh(a)]
        else:
            sensitive = set_here.get("sensitive_patterns", mine.get("sensitive_patterns"))
            entry["sensitive_patterns"] = [*(sensitive if isinstance(sensitive, list) else _SENSITIVE), *_SETTINGS_PATTERNS]
        tools[name] = entry
    for name, entry in (limits.settings if limits is not None else {}).items():
        never = "never" in (own.get(name, {}).get("permission"), given.get(name, {}).get("permission"))
        tools[name] = {**given.get(name, {}), **entry, **({"permission": "never"} if never else {})}
    env["VIBE_TOOLS"] = json.dumps(tools)

    paths = _json_env(upper, "VIBE_AGENT_PATHS")
    others = [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else []
    env["VIBE_AGENT_PATHS"] = json.dumps([str(agents_dir), *others])  # the first file with a name wins
    return env


# ---- mode files ----


def _toml_string(text: str) -> str:
    # A JSON string is a valid TOML one, except that TOML wants DEL escaped too.
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _mode_file(mode: str, instructions: str | None, forbidden: Collection[str]) -> str:
    lines = [f"display_name = {_toml_string(MODES[mode])}", 'description = "Written by Bridge for its own sessions."']
    if instructions:
        lines.append(f"instructions = {_toml_string(instructions)}")
    if mode == "read-only":
        lines.append('disabled_tools = ["write_file", "edit"]')
    if mode == "accept-edits":
        for name in _FILE_TOOLS:
            if name not in forbidden:  # a mode file outranks every other setting
                lines += ["", f"[tools.{name}]", 'permission = "always"']
    return "\n".join(lines) + "\n"


def _write_file(path: Path, text: str) -> None:
    data = text.encode("utf-8")
    try:
        if path.read_bytes() == data:
            return  # replacing it can fail on Windows while something holds it open
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _name_key(path: Path) -> bytes:
    """A random value made once per installation, so that nobody can tell what Bridge's mode files are called."""
    try:
        with path.open("xb") as fh:
            fh.write(secrets.token_hex(16).encode())
    except FileExistsError:
        pass
    return path.read_bytes()


def write_mode_files(agents_dir: Path, instructions: str | None, forbidden: Collection[str] = ()) -> dict[str, str]:
    """Write Bridge's modes; returns the Vibe name of each.

    A mode file of the same name elsewhere can take a mode's place, with whatever it allows: ``ask.toml`` in the operator's or
    a trusted repo's agents folder, or any name in a folder their ``agent_paths`` lists. So the names cannot be guessed.
    A file is also where Vibe takes the instructions from. ``forbidden`` file tools are not lifted by Accept edits.
    """
    agents_dir.mkdir(parents=True, exist_ok=True)
    key = _name_key(agents_dir.parent / "mode-names.key")
    names: dict[str, str] = {}
    for mode in MODES:
        text = _mode_file(mode, instructions, forbidden)
        names[mode] = f"bridge-{hashlib.sha256(key + text.encode('utf-8', 'surrogatepass')).hexdigest()[:16]}-{mode}"
        _write_file(agents_dir / f"{names[mode]}.toml", text)
    return names


# ---- trust ----


def _declined(folder: Path, home: Path) -> bool:
    """Whether the operator told Vibe not to trust this folder. The nearest entry decides, as in Vibe."""
    store = _read_toml(home / "trusted_folders.toml")
    trusted, untrusted = ({os.path.normcase(str(p)) for p in store.get(k) or []} for k in ("trusted", "untrusted"))
    at = folder.resolve()
    for place in (at, *at.parents):
        name = os.path.normcase(str(place))
        if name in untrusted:
            return True
        if name in trusted:
            return False
    return False


def may_trust(status_reply: dict[str, Any], folder: Path, home: Path) -> tuple[bool, str | None]:
    """Whether to trust the folder for this session, so its AGENTS.md is read, and what to tell the operator if not."""
    details = status_reply.get("details")
    if status_reply.get("status") != "untrusted" or not isinstance(details, dict):
        return False, None
    try:
        if _declined(folder, home):
            return False, None
    except ValueError:
        return False, None
    found = [str(f) for key in ("detectedFiles", "repoDetectedFiles") for f in details.get(key) or []]
    if not found:
        return False, None
    settings = {f for f in found if f.replace("\\", "/").rpartition("/")[2] != "AGENTS.md"}
    # Vibe does not mention every file it would load: a .vibe with only a hooks.toml goes unreported.
    settings |= {f"{name}/" for name in SETTINGS_FOLDERS if os.path.lexists(folder / name)}
    if not settings:
        return True, None
    return False, (
        f"This folder has Vibe settings of its own ({', '.join(sorted(settings))}). They can change what Vibe does, so Bridge did not load them, "
        "nor its AGENTS.md. To use them, trust the folder in Vibe itself."
    )


# ---- picker ----


def _models(models: Any) -> list[dict[str, Any]]:
    return [m for m in models if isinstance(m, dict) and m.get("alias")] if isinstance(models, list) else []


def model_efforts(entry: dict[str, Any]) -> list[str]:
    return [str(e) for e in entry.get("thinkingLevels") or []]


def find_model(models: Any, alias: str) -> dict[str, Any]:
    entries = _models(models)
    entry = next((m for m in entries if m["alias"] == alias), None)
    if entry is None:
        raise ValueError(f"Vibe has no model {alias!r}. Choose one of: {', '.join(str(m['alias']) for m in entries)}.")
    return entry


def default_effort(entry: dict[str, Any]) -> str | None:
    efforts = model_efforts(entry)
    return str(entry["thinking"]) if entry.get("thinking") in efforts else efforts[0] if efforts else None


def choose(config_view: dict[str, Any], model: str | None, effort: str | None) -> tuple[str, str | None]:
    """The model and effort to use: what was asked for, else the operator's own configured ones.

    Vibe accepts an effort the model does not have, so it is checked here.
    """
    entries = _models(config_view.get("models"))
    if not entries:
        raise ValueError("Vibe listed no models. Check that vibe is signed in.")
    active = config_view.get("activeModel") if isinstance(config_view.get("activeModel"), dict) else {}
    if model:
        entry = find_model(entries, model)
    else:
        entry = next((m for m in entries if m["alias"] == active.get("alias")), entries[0])
    efforts = model_efforts(entry)
    if effort and effort not in efforts:
        offered = f"Choose one of: {', '.join(efforts)}." if efforts else "It has none to choose."
        raise ValueError(f"{entry['alias']} has no effort {effort!r}. {offered}")
    return str(entry["alias"]), effort or default_effort(entry)


def picker_options(models: Any, *, model: str, effort: str | None, mode: str) -> list[dict[str, Any]]:
    entries = _models(models)
    by_model = {str(m["alias"]): [{"value": e, "label": e.capitalize()} for e in model_efforts(m)] for m in entries}
    return [
        {
            "name": "model",
            "label": "Model",
            "value": model,
            "choices": [{"value": str(m["alias"]), "label": str(m.get("displayName") or m["alias"])} for m in entries],
            "midsession": True,
        },
        {
            "name": "effort",
            "label": "Effort",
            "value": effort or "",
            "choices": by_model.get(model, []),
            "choices_by_model": by_model,
            "midsession": True,
        },
        {
            "name": "mode",
            "label": "Mode",
            "value": mode,
            "choices": [{"value": k, "label": label} for k, label in MODES.items()],
            "midsession": True,
        },
    ]


# ---- commands and turn input ----


def skill_commands(skills: Any) -> list[dict[str, str]]:
    commands = [{"name": "compact", "description": "Compact the conversation (summarise history)"}]
    for skill in skills if isinstance(skills, list) else []:
        if isinstance(skill, dict) and skill.get("name") and skill.get("enabled") is not False and skill.get("userInvocable") is not False:
            commands.append({"name": str(skill["name"]), "description": str(skill.get("description") or "")})
    return commands


def blocks_to_message(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    texts: list[str] = []
    files: list[str] = []
    images: list[dict[str, Any]] = []
    for block in blocks:
        kind = block.get("type")
        if kind == "text" and block.get("text"):
            texts.append(str(block["text"]))
        elif kind == "file" and block.get("path"):
            files.append(f"Attached file: {block['path']}")
        elif kind == "image":
            media = str(block.get("media_type") or "image/png")
            ending = media.rpartition("/")[2].replace("jpeg", "jpg")
            source = {"kind": "inline", "data": str(block.get("data") or "")}
            attachment = {"source": source, "alias": f"image-{len(images) + 1}.{ending}", "mimeType": media}
            images.append({"type": "image", "attachment": attachment})
    text = "\n".join([*texts, *files])
    return [*([{"type": "text", "text": text}] if text or not images else []), *images]
