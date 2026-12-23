"""What Bridge sends Codex: modes, picker options, blueprint tool limits and turn input (ON-036)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Mode:
    label: str
    approval_policy: str
    sandbox: str
    reviewer: str
    collaboration: str


# Full access and the "never ask" policy are left out on purpose.
MODES: dict[str, Mode] = {
    "default": Mode("Default", "on-request", "workspaceWrite", "user", "default"),
    "ask": Mode("Ask first", "untrusted", "workspaceWrite", "user", "default"),
    "plan": Mode("Plan", "on-request", "readOnly", "user", "plan"),
    "read-only": Mode("Read-only", "on-request", "readOnly", "user", "default"),
    "auto-review": Mode("Auto-review", "on-request", "workspaceWrite", "auto_review", "default"),
}
# Claude's names, so a blueprint can move over. "auto" is never auto-review: that is chosen on purpose.
_MODE_ALIASES = {"acceptEdits": "default", "accept-edits": "default", "auto": "default"}
_EFFORT_LABELS = {"xhigh": "Extra High"}

COMMANDS: list[dict[str, str]] = [
    {"name": "compact", "description": "Compact the conversation (summarise history)"},
    {"name": "review", "description": "Review uncommitted changes, or what you describe"},
]


def normalise_mode(name: str | None) -> str:
    """Bridge's mode for a name that may be Claude's. Raises ValueError for any other name."""
    if not name:
        return "default"
    mode = _MODE_ALIASES.get(name, name)
    if mode not in MODES:
        raise ValueError(f"Codex has no mode {name!r}. Choose one of: {', '.join(MODES)}.")
    return mode


def writes(mode: str) -> bool:
    return MODES[mode].sandbox == "workspaceWrite"


def settings_params(thread_id: str, mode: str, model: str, effort: str | None) -> dict[str, Any]:
    """thread/settings/update: every setting a mode stands for, always all of them together."""
    m = MODES[mode]
    policy: dict[str, Any] = {"type": m.sandbox, "networkAccess": False}
    if m.sandbox == "workspaceWrite":
        policy["writableRoots"] = []
    return {
        "threadId": thread_id,
        "approvalPolicy": m.approval_policy,
        "approvalsReviewer": m.reviewer,
        "sandboxPolicy": policy,
        "model": model,
        "effort": effort,
        "collaborationMode": {
            "mode": m.collaboration,
            "settings": {"model": model, "reasoning_effort": effort, "developer_instructions": None},
        },
    }


def settings_match(settings: dict[str, Any], mode: str, model: str, effort: str | None) -> bool:
    """True when the settings Codex reports in force are exactly the ones asked for."""
    m = MODES[mode]
    sandbox = settings.get("sandboxPolicy")
    collaboration = settings.get("collaborationMode")
    if not isinstance(sandbox, dict) or not isinstance(collaboration, dict):
        return False
    return (
        sandbox.get("type") == m.sandbox
        and not sandbox.get("networkAccess")
        and not sandbox.get("writableRoots")
        and settings.get("approvalPolicy") == m.approval_policy
        and settings.get("approvalsReviewer") == m.reviewer
        and collaboration.get("mode") == m.collaboration
        and settings.get("model") == model
        and settings.get("effort") == effort
    )


# ---- picker ----


def visible_models(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in models if isinstance(m, dict) and m.get("model") and not m.get("hidden")]


def model_efforts(entry: dict[str, Any]) -> list[str]:
    return [
        str(e["reasoningEffort"])
        for e in entry.get("supportedReasoningEfforts") or []
        if isinstance(e, dict) and e.get("reasoningEffort")
    ]


def _effort_choices(entry: dict[str, Any]) -> list[dict[str, str]]:
    return [{"value": e, "label": _EFFORT_LABELS.get(e, e.capitalize())} for e in model_efforts(entry)]


def picker_options(
    models: list[dict[str, Any]], *, model: str, effort: str | None, mode: str
) -> list[dict[str, Any]]:
    # Always every mode, also in a session a blueprint pins to read-only: Bridge offers the choices of
    # the last session opened to the next new one. The session refuses a mode it may not use.
    entries = visible_models(models)
    by_model = {str(m["model"]): _effort_choices(m) for m in entries}
    return [
        {
            "name": "model",
            "label": "Model",
            "value": model,
            "choices": [
                {"value": str(m["model"]), "label": str(m.get("displayName") or m["model"])}
                for m in entries
            ],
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
            "choices": [{"value": k, "label": m.label} for k, m in MODES.items()],
            "midsession": True,
        },
    ]


# ---- blueprint tool limits ----

_EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
_WEB_TOOLS = ("WebSearch", "WebFetch")
_AGENT_TOOLS = ("Task", "Agent")
# Covered by Codex's shell, its image viewer (Read), or harmless to have.
_ALWAYS_THERE = ("Read", "Bash", "Grep", "Glob", "LS", "TodoWrite", "AskUserQuestion", "Skill")


@dataclass(frozen=True)
class ToolLimits:
    """Thread config that switches off what a blueprint does not list."""

    config: dict[str, Any] = field(default_factory=dict)
    read_only: bool = False
    skills: bool = True


def tool_limits(tools: list[str], mcp_servers: list[str]) -> ToolLimits:
    """Codex's version of a Claude tool allowlist. Raises ValueError when it cannot be enforced."""
    listed = set(tools)
    if "Bash" not in listed:
        raise ValueError(
            "Codex cannot run without its shell. Add Bash to this blueprint's tools, or use another harness."
        )
    if "Read" not in listed:
        raise ValueError(
            "Codex's image viewer cannot be switched off. Add Read to this blueprint's tools, "
            "or use another harness."
        )
    for group, what in ((_EDIT_TOOLS, "one tool for all edits"), (_WEB_TOOLS, "one web tool")):
        missing = [t for t in group if t not in listed]
        if missing and len(missing) < len(group):
            raise ValueError(f"Codex has {what}. List {', '.join(missing)} too, or none of {', '.join(group)}.")

    kept_servers: set[str] = set()
    for tool in tools:
        if tool in _ALWAYS_THERE + _EDIT_TOOLS + _WEB_TOOLS + _AGENT_TOOLS:
            continue
        if not tool.startswith("mcp__"):
            raise ValueError(f"Codex has no tool like {tool!r}. Remove it from this blueprint's tools.")
        server = tool.removeprefix("mcp__").removesuffix("__*")
        if server in mcp_servers:
            kept_servers.add(server)
        elif server.partition("__")[0] in mcp_servers:
            whole = f"mcp__{server.partition('__')[0]}"
            raise ValueError(f"Codex can only allow a whole MCP server. List {whole} instead of {tool}.")
        else:
            raise ValueError(f"Codex has no MCP server for {tool!r}. Remove it, or add the server to Codex.")

    # Plugins and apps bring tools of their own, and Claude has no name for making images, so no list
    # can allow them. Skill still allows the operator's own skills.
    config: dict[str, Any] = {
        "features.plugins": False,
        "features.apps": False,
        "features.image_generation": False,
    }
    if not listed.intersection(_WEB_TOOLS):
        config["web_search"] = "disabled"
    if not listed.intersection(_AGENT_TOOLS):
        config["agents.enabled"] = False
        config["features.multi_agent"] = False
        config["features.multi_agent_v2"] = False
    for server in mcp_servers:
        if server not in kept_servers:
            config[f"mcp_servers.{server}.enabled"] = False
    return ToolLimits(config, read_only=not listed.intersection(_EDIT_TOOLS), skills="Skill" in listed)


# ---- commands and turn input ----


def skill_commands(skills: list[dict[str, Any]]) -> list[dict[str, str]]:
    commands = [dict(c) for c in COMMANDS]
    for skill in skills:
        if skill.get("enabled") is not False and skill.get("name"):
            commands.append(
                {"name": str(skill["name"]), "description": str(skill.get("description") or "")}
            )
    return commands


def blocks_to_input(blocks: list[dict[str, Any]], skills: dict[str, str]) -> list[dict[str, Any]]:
    """Codex turn input. ``skills`` maps a skill's name to its file, for ``/name`` at the start."""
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
            images.append({"type": "image", "url": f"data:{media};base64,{block.get('data') or ''}"})

    text = "\n".join([*texts, *files])
    used: list[dict[str, Any]] = []
    if text.startswith("/"):
        name = text[1:].split(None, 1)[0] if text[1:].split() else ""
        if name in skills:
            text = "$" + text[1:]
            used.append({"type": "skill", "name": name, "path": skills[name]})
    items = [{"type": "text", "text": text}] if text or not images else []
    return [*items, *used, *images]
