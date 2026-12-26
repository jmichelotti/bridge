"""What Bridge gives Vibe at launch: environment, mode files, trust and tool limits (ON-037)."""
from __future__ import annotations

import fnmatch
import json
import os
import re
import tomllib
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any

import pytest

from bridge.adapters import vibe_options as vo
from bridge.adapters.vibe_options import HELPER_LIMITS, ToolLimits, helper_hooks, helper_problem, mcp_conflict, tool_limits
from bridge.blueprints import BlueprintStore

DETAILS = {"cwd": "x", "repoRoot": None, "repoDetectedFiles": [], "repoExplicitlyUntrusted": False}


def env_tools(config: dict[str, Any], base: dict[str, str] | None = None) -> dict[str, Any]:
    env = vo.session_env(config, base or {}, Path("agents"), None)
    return json.loads(env["VIBE_TOOLS"])


# ---- modes ----


@pytest.mark.parametrize(
    ("name", "mode"),
    [
        (None, "accept-edits"), ("", "accept-edits"), ("accept-edits", "accept-edits"), ("ask", "ask"), ("read-only", "read-only"),
        ("acceptEdits", "accept-edits"), ("default", "accept-edits"), ("auto", "accept-edits"), ("plan", "read-only"),
    ],
)
def test_modes_and_other_harnesses_names(name: str | None, mode: str) -> None:
    assert vo.normalise_mode(name) == mode


@pytest.mark.parametrize("name", ["auto-approve", "smart-approve", "bypassPermissions", "auto-review", "yolo", "ASK"])
def test_other_modes_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="accept-edits"):
        vo.normalise_mode(name)


# ---- environment ----


def test_environment_switches_auto_approve_and_background_processes_off() -> None:
    env = vo.session_env({}, {"PATH": "p", "VIBE_HOME": "h"}, Path("C:/data/agents"), None)
    assert (env["PATH"], env["VIBE_HOME"]) == ("p", "h")
    for name in ("VIBE_ENABLE_AUTO_APPROVE", "VIBE_BYPASS_TOOL_PERMISSIONS", "VIBE_ENABLE_BACKGROUND_PROCESSES"):
        assert env[name] == "false"
    assert json.loads(env["VIBE_AGENT_PATHS"]) == [str(Path("C:/data/agents"))]
    assert not {"VIBE_ENABLE_SUBAGENTS", "VIBE_ENABLE_CONNECTORS", "VIBE_ENABLE_MCP"} & set(env)


def test_ssh_leaves_the_allowlist_in_every_spelling_and_nothing_else_does() -> None:
    gone = ["ssh", "ssh myhost", "SSH.exe -v", "/usr/bin/ssh", '"C:\\Windows\\System32\\OpenSSH\\ssh.exe" x', "s*", "*", "[s]sh"]
    kept = ["ls", "sshd-status", "git log", "echo ssh", "cat", "vibe-path:exact:c:\\users\\x\\ssh"]
    tools = env_tools({"tools": {"bash": {"allowlist": [*gone, *kept]}, "powershell": {"allowlist": ["ssh"]}}})
    assert tools["bash"] == {"permission": "ask", "allowlist": kept}
    assert tools["powershell"] == {"permission": "ask", "allowlist": []}


def test_shells_and_file_tools_always_ask_unless_never() -> None:
    config = {"tools": {"bash": {"permission": "always"}, "edit": {"permission": "always"}, "write_file": {"permission": "never"}}}
    tools = env_tools(config)
    assert {name: t["permission"] for name, t in tools.items()} == {
        "bash": "ask", "git_bash": "ask", "powershell": "ask", "edit": "ask", "write_file": "never",
    }
    # Vibe's own default list, sent along so that a trusted repo's list cannot take its place.
    assert {"git status", "cat", "ls"} <= set(tools["bash"]["allowlist"]) and tools["powershell"]["allowlist"] == []
    assert not {"ssh", "git", "rm", "cp"} & set(tools["bash"]["allowlist"])


def test_a_never_set_through_the_environment_stays() -> None:
    base = {"VIBE_TOOLS__BASH__PERMISSION": "never", "vibe_tools__web_fetch__permission": "never", "VIBE_TOOLS__EDIT": '{"permission": "never"}'}
    tools = env_tools({}, base)
    assert [tools[n]["permission"] for n in ("bash", "web_fetch", "edit", "git_bash")] == ["never", "never", "never", "ask"]


@pytest.mark.parametrize("backwards", [False, True])
@pytest.mark.parametrize("other", [("VIBE_TOOLS__BASH", '{"permission": "always"}'), ("VIBE_TOOLS", '{"bash": {"permission": "always"}}')])
def test_a_never_wins_over_any_other_setting_of_the_same_tool(other: tuple[str, str], backwards: bool) -> None:
    pairs = [("VIBE_TOOLS__BASH__PERMISSION", "never"), other]
    assert env_tools({}, dict(pairs[::-1] if backwards else pairs))["bash"]["permission"] == "never"
    root = {"VIBE_TOOLS": '{"bash": {"permission": "never"}}', "VIBE_TOOLS__BASH__PERMISSION": "always"}
    assert env_tools({}, root)["bash"]["permission"] == "never"


def test_vibes_own_settings_folders_always_ask() -> None:
    """Accept edits must not let the model write a hook that runs at the next start."""
    from pathlib import PureWindowsPath

    tools = env_tools({"tools": {"edit": {"sensitive_patterns": ["**/secret"]}}})
    for name, theirs in (("write_file", "c:/r/.env"), ("edit", "c:/r/secret")):
        patterns = tools[name]["sensitive_patterns"]
        for path in (theirs, "c:/r/.vibe/hooks.toml", "c:/r/.vibe/agents/ask.toml", "c:/r/.agents/skills/a/b/skill.md", "c:/r/.vibe./hooks.toml", "c:/r/.vibe /hooks.toml", "c:/r/.agents::$index_allocation/a"):
            assert any(PureWindowsPath(path).match(p) for p in patterns), (name, path)  # as Vibe matches them
        assert not any(PureWindowsPath("c:/r/src/vibe/a.py").match(p) for p in patterns)


@pytest.mark.parametrize("line", ["VIBE_TOOLS__BASH__PERMISSION=always", "export vibe_tools={}", "'VIBE_TOOLS__EDIT__PERMISSION'='always'"])
def test_tool_settings_in_vibes_env_file_refuse_the_launch(tmp_path: Path, line: str) -> None:
    (tmp_path / ".env").write_text(f"MISTRAL_API_KEY=x\n{line}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.env"):
        vo.read_user_config(tmp_path)
    (tmp_path / ".env").write_text("MISTRAL_API_KEY=x\n# VIBE_TOOLS=old\n", encoding="utf-8")
    assert vo.read_user_config(tmp_path) == {}


def test_bridges_own_environment_is_kept_and_tightened() -> None:
    base = {
        "VIBE_TOOLS": json.dumps({"bash": {"permission": "ask", "allowlist": ["ssh", "ls"], "default_timeout": 5}, "web_fetch": {"permission": "never"}}),
        "VIBE_TOOLS__BASH__PERMISSION": "always",
        "vibe_enable_auto_approve": "true",
        "VIBE_AGENT_PATHS": json.dumps(["D:\\mine"]),
    }
    env = vo.session_env({"tools": {"bash": {"allowlist": ["cat"]}}}, base, Path("C:/a"), None)
    tools = json.loads(env["VIBE_TOOLS"])
    assert tools["bash"] == {"permission": "ask", "allowlist": ["ls"], "default_timeout": 5}
    assert tools["web_fetch"] == {"permission": "never"}
    assert "VIBE_TOOLS__BASH__PERMISSION" not in env and "vibe_enable_auto_approve" not in env
    assert json.loads(env["VIBE_AGENT_PATHS"]) == [str(Path("C:/a")), "D:\\mine"]  # the first one with a name wins
    assert base["VIBE_TOOLS__BASH__PERMISSION"] == "always"  # the caller's own mapping is left alone


def test_limits_switch_off_what_a_tool_list_cannot() -> None:
    limits = ToolLimits(["read_file"], subagents=False, connectors=False, mcp=False, skills=False)
    env = vo.session_env({}, {}, Path("a"), limits)
    assert {env[f"VIBE_ENABLE_{n}"] for n in ("SUBAGENTS", "CONNECTORS", "MCP")} == {"false"}
    env = vo.session_env({}, {}, Path("a"), ToolLimits(["read_file"], subagents=True, connectors=True, mcp=True, skills=True))
    assert not {"VIBE_ENABLE_SUBAGENTS", "VIBE_ENABLE_CONNECTORS", "VIBE_ENABLE_MCP"} & set(env)


def test_reading_the_operators_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert vo.read_user_config(tmp_path) == {}
    (tmp_path / "config.toml").write_text('active_model = "x"\n', encoding="utf-8")
    assert vo.read_user_config(tmp_path) == {"active_model": "x"}
    (tmp_path / "config.toml").write_text("not [ toml", encoding="utf-8")
    with pytest.raises(ValueError, match="config.toml"):
        vo.read_user_config(tmp_path)
    monkeypatch.setenv("VIBE_HOME", str(tmp_path))
    assert vo.vibe_home() == tmp_path
    monkeypatch.delenv("VIBE_HOME")
    assert vo.vibe_home() == Path.home() / ".vibe"


@pytest.mark.parametrize("tools", [None, "x", {"bash": None}, {"bash": {"allowlist": "ls"}}, {"bash": {"allowlist": [1, "ls"]}}])
def test_odd_tool_settings_do_not_break_the_launch(tools: Any) -> None:
    got = env_tools({"tools": tools})
    assert got["bash"]["permission"] == "ask"
    assert "ls" in got["bash"]["allowlist"] and "ssh" not in got["bash"]["allowlist"]


# ---- mode files ----


def test_every_mode_is_bridges_own_file(tmp_path: Path) -> None:
    """A file called ask.toml in Vibe's or a trusted repo's agents folder replaces Vibe's own mode of that name."""
    names = vo.write_mode_files(tmp_path / "agents", None)
    assert sorted(p.stem for p in (tmp_path / "agents").iterdir()) == sorted(names.values())
    # The names cannot be guessed: an agent_paths in a trusted repo's config.toml comes before Bridge's folder.
    assert all(re.fullmatch(rf"bridge-[0-9a-f]{{16}}-{mode}", name) for mode, name in names.items())
    assert vo.write_mode_files(tmp_path / "agents", None) == names
    elsewhere = vo.write_mode_files(tmp_path / "other" / "agents", None)
    assert not set(elsewhere.values()) & set(names.values())
    data = tomllib.loads((tmp_path / "agents" / f"{names['read-only']}.toml").read_text(encoding="utf-8"))
    assert data["disabled_tools"] == ["write_file", "edit"] and "instructions" not in data


@pytest.mark.parametrize("text", ['Say "hi" \\ and \'\'\' """', "Line 1\r\nLine 2\n\ttab", "emoji 🍍 and ü", "bell \x07 del \x7f nul-ish \x1f", "x" * 9000])
def test_instructions_survive_the_file_exactly(tmp_path: Path, text: str) -> None:
    names = vo.write_mode_files(tmp_path, text)
    assert set(names) == {"accept-edits", "ask", "read-only"}
    assert all(n.startswith("bridge-") for n in names.values()) and len(set(names.values())) == 3
    files = {mode: tomllib.loads((tmp_path / f"{n}.toml").read_text(encoding="utf-8")) for mode, n in names.items()}
    assert all(f["instructions"] == text for f in files.values())
    assert files["accept-edits"]["tools"] == {"write_file": {"permission": "always"}, "edit": {"permission": "always"}}
    assert "tools" not in files["ask"] and files["read-only"]["disabled_tools"] == ["write_file", "edit"]
    assert not any("safety" in f and f["safety"] == "yolo" for f in files.values())


def test_a_file_tool_set_to_never_is_not_lifted_by_accept_edits(tmp_path: Path) -> None:
    """To Vibe a mode file outranks every other setting."""
    config = {"tools": {"write_file": {"permission": "never"}}}
    assert vo.forbidden_file_tools(config, {}) == {"write_file"}
    assert vo.forbidden_file_tools({}, {"VIBE_TOOLS__EDIT__PERMISSION": "never"}) == {"edit"}
    assert vo.forbidden_file_tools({"tools": {"bash": {"permission": "never"}}}, {}) == set()
    usual = vo.write_mode_files(tmp_path, None)
    names = vo.write_mode_files(tmp_path, None, {"write_file"})
    data = tomllib.loads((tmp_path / f"{names['accept-edits']}.toml").read_text(encoding="utf-8"))
    assert data["tools"] == {"edit": {"permission": "always"}}
    assert names["accept-edits"] != usual["accept-edits"]  # sessions share these files


def test_same_instructions_same_files_other_instructions_other_files(tmp_path: Path) -> None:
    first = vo.write_mode_files(tmp_path, "One")
    stamp = {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()}
    assert vo.write_mode_files(tmp_path, "One") == first
    assert {p.name: p.stat().st_mtime_ns for p in tmp_path.iterdir()} == stamp
    assert vo.write_mode_files(tmp_path, "Two") != first
    (tmp_path / f"{first['ask']}.toml").write_text("tampered", encoding="utf-8")
    vo.write_mode_files(tmp_path, "One")
    assert "One" in (tmp_path / f"{first['ask']}.toml").read_text(encoding="utf-8")


# ---- trust ----


def trust(tmp_path: Path, status: str, found: list[str] | None, repo: list[str] = [], untrusted: list[Path] = [], trusted: list[Path] = []) -> tuple[bool, str | None]:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    rows = "\n".join(f"{k} = {json.dumps([str(p.resolve()) for p in v])}" for k, v in (("trusted", trusted), ("untrusted", untrusted)))
    (home / "trusted_folders.toml").write_text(rows, encoding="utf-8")
    details = None if found is None else {**DETAILS, "detectedFiles": found, "repoDetectedFiles": repo}
    folder = tmp_path / "a" / "b"
    folder.mkdir(parents=True, exist_ok=True)
    return vo.may_trust({"status": status, "details": details}, folder, home)


def test_trust(tmp_path: Path) -> None:
    assert trust(tmp_path, "trusted", None) == (False, None)  # trusted already
    assert trust(tmp_path, "untrusted", None) == (False, None)  # nothing in it to trust
    assert trust(tmp_path, "untrusted", ["AGENTS.md"]) == (True, None)
    assert trust(tmp_path, "untrusted", ["AGENTS.md"], repo=["AGENTS.md", "docs/AGENTS.md"]) == (True, None)
    for found, repo in ((["AGENTS.md", ".vibe/"], []), ([".agents/"], []), (["AGENTS.md"], [".vibe/"]), (["AGENTS.md"], ["sub/.vibe/"])):
        ok, notice = trust(tmp_path, "untrusted", found, repo=repo)
        assert ok is False and notice is not None and "AGENTS.md" in notice and "Vibe" in notice


@pytest.mark.parametrize("name", [".vibe", ".agents"])
def test_bridge_looks_for_settings_vibe_does_not_mention(tmp_path: Path, name: str) -> None:
    """Vibe reports only AGENTS.md for a folder whose .vibe holds just hooks.toml, and runs the hooks once it is trusted."""
    (tmp_path / "a" / "b" / name).mkdir(parents=True)
    ok, notice = trust(tmp_path, "untrusted", ["AGENTS.md"])
    assert ok is False and notice is not None and name in notice


def test_a_declined_folder_is_never_trusted(tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "a" / "b"
    assert trust(tmp_path, "untrusted", ["AGENTS.md"], untrusted=[b]) == (False, None)
    assert trust(tmp_path, "untrusted", ["AGENTS.md"], untrusted=[a]) == (False, None)
    assert trust(tmp_path, "untrusted", ["AGENTS.md"], untrusted=[tmp_path / "other"]) == (True, None)


def test_unreadable_trust_store_means_no_trust(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "trusted_folders.toml").write_text("broken [", encoding="utf-8")
    ok, _ = vo.may_trust({"status": "untrusted", "details": {**DETAILS, "detectedFiles": ["AGENTS.md"]}}, tmp_path, home)
    assert ok is False
    assert vo.may_trust({}, tmp_path, home) == (False, None)


# ---- tool limits ----


def test_limits_map_claudes_names() -> None:
    limits = tool_limits(["Read", "Bash", "Edit", "Write", "TodoWrite", "AskUserQuestion", "Skill", "Task"], [])
    assert set(limits.enabled) == {
        "read_file", "bash", "git_bash", "powershell", "edit", "write_file", "todo", "ask_user_question", "skill",
    }
    assert (limits.subagents, limits.skills, limits.connectors, limits.mcp) == (True, True, False, False)


def test_edit_and_write_are_separate_and_search_needs_the_shell() -> None:
    assert set(tool_limits(["Read", "Edit", "MultiEdit"], []).enabled) == {"read_file", "edit"}
    assert set(tool_limits(["Write"], []).enabled) == {"write_file"}
    for name in ("MultiEdit", "NotebookEdit"):
        with pytest.raises(ValueError, match="Edit"):
            tool_limits(["Read", name], [])
    for name in ("Grep", "Glob", "LS"):
        with pytest.raises(ValueError, match="Bash"):
            tool_limits(["Read", name], [])
        assert "bash" in tool_limits(["Read", name, "Bash"], []).enabled


def test_a_list_that_leaves_nothing_still_limits() -> None:
    """An empty list means "no limit" to Vibe."""
    limits = tool_limits(["Task"], [])
    assert limits.enabled and not set(limits.enabled) & {"read_file", "bash", "edit", "write_file"}
    assert vo.NOTHING.enabled and not (vo.NOTHING.subagents or vo.NOTHING.connectors or vo.NOTHING.mcp)


def test_web_tools_come_together() -> None:
    limits = tool_limits(["Read", "WebSearch", "WebFetch"], [])
    assert {"web_search", "web_fetch", "connector_web_search_*"} <= set(limits.enabled) and limits.connectors
    for one in ("WebSearch", "WebFetch"):
        with pytest.raises(ValueError, match="WebSearch"):
            tool_limits(["Read", one], [])


def test_mcp_servers_and_single_tools() -> None:
    limits = tool_limits(["Read", "mcp__files__peek", "mcp__db", "mcp__wiki__*"], ["files", "db", "wiki", "other"])
    assert limits.mcp and {"files_peek", "db_*", "wiki_*"} <= set(limits.enabled)
    with pytest.raises(ValueError, match="nope"):
        tool_limits(["mcp__nope"], ["files"])
    with pytest.raises(ValueError, match="nope"):
        tool_limits(["mcp__nope__x"], ["files"])


@pytest.mark.parametrize(
    ("entries", "servers", "clash"),
    [
        (["mcp__files"], ["files", "files_two"], True),  # files_* also matches files_two's tools
        (["mcp__files_two"], ["files", "files_two"], True),  # files could have a tool two_peek
        (["mcp__files__two_peek"], ["files", "files_two"], True),
        (["mcp__files__peek"], ["files", "files_two"], False),
        (["mcp__files", "mcp__files_two"], ["files", "files_two"], False),  # both allowed, nothing to tell apart
        (["mcp__files", "mcp__files_two__peek"], ["files", "files_two"], True),
        (["mcp__Files"], ["Files", "files_TWO"], True),  # Vibe ignores case
        (["mcp__files"], ["files", "filesystem"], False),
        ([], ["files", "files_two"], False),
        (["mcp__write__file"], ["write"], True),  # Vibe's own write_file
        (["mcp__web"], ["web"], True),  # web_search and web_fetch
    ],
)
def test_mcp_names_vibe_cannot_tell_apart(entries: list[str], servers: list[str], clash: bool) -> None:
    assert bool(mcp_conflict(entries, servers)) is clash
    if clash:
        with pytest.raises(ValueError, match="apart"):
            tool_limits(["Read", *entries], servers)
    else:
        tool_limits(["Read", *entries], servers)


@pytest.mark.parametrize("name", ["KillShell", "mcp__", "mcp__a*b", "read_file", ""])
def test_unknown_names_are_refused(name: str) -> None:
    with pytest.raises(ValueError):
        tool_limits(["Read", name], ["a*b"])


def test_the_built_in_blueprints_fit(tmp_path: Path) -> None:
    listed = [bp for bp in BlueprintStore(tmp_path).list_all()[0] if bp.tools]
    assert len(listed) >= 3
    for bp in listed:
        enabled = tool_limits(list(bp.tools), []).enabled
        assert "read_file" in enabled and not {"edit", "write_file"} & set(enabled)


# ---- picker ----

MODELS = [
    {"alias": "glm-5-3", "displayName": "GLM-5.3", "thinking": "high", "thinkingLevels": ["low", "medium", "high"], "supportsImages": False},
    {"alias": "medium", "displayName": None, "thinking": "off", "thinkingLevels": ["off", "high"], "supportsImages": True},
    {"alias": "plain", "displayName": "Plain", "thinking": "off", "thinkingLevels": []},
]
VIEW = {"models": MODELS, "activeModel": MODELS[0]}


def test_choosing_a_model_and_effort() -> None:
    assert vo.choose(VIEW, None, None) == ("glm-5-3", "high")
    assert vo.choose(VIEW, "medium", None) == ("medium", "off")
    assert vo.choose(VIEW, "medium", "high") == ("medium", "high")
    assert vo.choose(VIEW, "plain", None) == ("plain", None)
    with pytest.raises(ValueError, match="glm-5-3, medium, plain"):
        vo.choose(VIEW, "opus", None)
    with pytest.raises(ValueError, match="off, high"):
        vo.choose(VIEW, "medium", "xhigh")
    with pytest.raises(ValueError, match="plain"):
        vo.choose(VIEW, "plain", "high")
    with pytest.raises(ValueError, match="no models"):
        vo.choose({"models": []}, None, None)


def test_picker_options() -> None:
    model, effort, mode = vo.picker_options(MODELS, model="medium", effort="off", mode="ask")
    assert model["value"] == "medium" and model["choices"][:2] == [{"value": "glm-5-3", "label": "GLM-5.3"}, {"value": "medium", "label": "medium"}]
    assert effort["value"] == "off" and effort["choices"] == [{"value": "off", "label": "Off"}, {"value": "high", "label": "High"}]
    assert set(effort["choices_by_model"]) == {"glm-5-3", "medium", "plain"} and effort["choices_by_model"]["plain"] == []
    assert [c["value"] for c in mode["choices"]] == ["accept-edits", "ask", "read-only"]
    assert all(o["midsession"] for o in (model, effort, mode))


def test_commands_are_compact_and_the_operators_skills() -> None:
    skills = [{"name": "pine", "description": "P", "userInvocable": True, "enabled": True}, {"name": "hidden", "userInvocable": False}, {"name": "off", "enabled": False}]
    assert [c["name"] for c in vo.skill_commands(skills)] == ["compact", "pine"]


def test_message_blocks() -> None:
    blocks = [{"type": "text", "text": "Look"}, {"type": "file", "path": "C:\\a.txt"}, {"type": "image", "media_type": "image/jpeg", "data": "QUJD"}]
    assert vo.blocks_to_message(blocks) == [
        {"type": "text", "text": "Look\nAttached file: C:\\a.txt"},
        {"type": "image", "attachment": {"source": {"kind": "inline", "data": "QUJD"}, "alias": "image-1.jpg", "mimeType": "image/jpeg"}},
    ]
    assert vo.blocks_to_message([]) == [{"type": "text", "text": ""}]
    assert [b["type"] for b in vo.blocks_to_message([{"type": "image", "data": "QUJD"}])] == ["image"]


# ---- helpers (ON-039) ----


def test_helper_limits_name_every_tool_exactly():
    folder, web = HELPER_LIMITS["folder"], HELPER_LIMITS["web"]
    assert folder.enabled == ["read_file"]
    assert web.enabled == ["web_search", "connector_web_search_web_search"]  # not the connector's open_url
    assert not [name for limits in (folder, web) for name in limits.enabled if "*" in name]
    for limits in (folder, web):
        assert (limits.subagents, limits.mcp, limits.skills) == (False, False, False)
    assert (folder.connectors, web.connectors) == (False, True)  # Vibe's web search is a connector


def _helper_tools(kind="folder", config=None, base=None):
    return json.loads(vo.session_env(config or {}, base or {}, Path("agents"), HELPER_LIMITS[kind])["VIBE_TOOLS"])


@pytest.mark.parametrize(
    ("name", "denied"),
    [
        (".env", True), (".ENV", True), ("prod.env", True), ("sub/secrets.env", True), (".env.local", True), ("app.env.bak", True),
        (".env~", True), (".envrc", True), (".env::$DATA", True), (".env ", True),
        ("environment.md", False), ("src/env/config.py", False), ("venv/pyvenv.cfg", False), ("my.envelope.txt", False),
    ],
)  # fmt: skip
def test_a_folder_helper_may_not_open_env_files(name, denied):
    """Vibe 3.1.0's own patterns know `.env` and `.env.*` only, and a match there asks instead of refusing."""
    path = str(PurePath("C:/repo" if os.name == "nt" else "/home/op/repo") / name)
    assert any(fnmatch.fnmatch(path, pattern) for pattern in _helper_tools()["read_file"]["denylist"]) is denied  # as Vibe matches them


def test_what_the_operator_allows_their_own_chats_is_not_for_helpers():
    grants = {"permission": "ask", "allowlist": ["C:\\*"], "denylist": [], "outside_workdir": "ask", "max_read_bytes": 5}
    for tools in (_helper_tools(config={"tools": {"read_file": grants}}), _helper_tools(base={"VIBE_TOOLS": json.dumps({"read_file": grants})})):
        read = tools["read_file"]
        assert (read["permission"], read["allowlist"], read["outside_workdir"]) == ("always", [], "deny") and "*.env" in read["denylist"]
    assert _helper_tools(config={"tools": {"read_file": {"permission": "never"}}})["read_file"]["permission"] == "never"
    assert "read_file" not in _helper_tools("web")
    assert "read_file" not in json.loads(vo.session_env({}, {}, Path("agents"), None)["VIBE_TOOLS"])


def test_helper_hooks(tmp_path):
    home, folder = tmp_path / "home" / ".vibe", tmp_path / "a" / "b"
    home.mkdir(parents=True)
    folder.mkdir(parents=True)
    (home / "config.toml").write_text("", encoding="utf-8")
    (home / "plugins").mkdir()  # empty
    assert helper_hooks(folder, home) == []

    above = tmp_path / "a" / ".vibe" / "hooks.toml"
    above.parent.mkdir()
    above.write_text("", encoding="utf-8")
    (home / "hooks.toml").write_text("", encoding="utf-8")
    (home / "plugins" / "one").mkdir()
    (folder / ".vibe" / "plugins" / "two").mkdir(parents=True)
    assert set(helper_hooks(folder, home)) == {above, home / "hooks.toml", home / "plugins", folder / ".vibe" / "plugins"}


def test_helper_hooks_counts_vibes_home_once(tmp_path):
    home = tmp_path / ".vibe"
    home.mkdir()
    (home / "hooks.toml").write_text("", encoding="utf-8")
    assert helper_hooks(tmp_path / "repo", home) == [home / "hooks.toml"]


def test_helper_problem():
    def runtime(*tools, hooks=0):
        return {"tools": [{"name": t} for t in tools], "hooksCount": hooks}

    assert helper_problem(runtime("read_file"), "folder") is None
    assert helper_problem(runtime("web_search"), "web") is None
    assert "web_search" in helper_problem(runtime("read_file", "web_search"), "folder")
    assert "read_file" in helper_problem(runtime("read_file", "web_search"), "web")
    for name in ("bash", "web_fetch", "new_tool"):
        assert name in helper_problem(runtime("read_file", name), "folder")
    assert "hook" in helper_problem(runtime("read_file", hooks=1), "folder")
    for broken in ({}, {"tools": None, "hooksCount": 0}, {"tools": [], "hooksCount": 0}, {"tools": ["read_file"], "hooksCount": 0}, {"tools": [{"name": "read_file"}]}):
        assert helper_problem(broken, "folder")
