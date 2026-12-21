import asyncio
import functools
import json
import os
import sys
import time
from pathlib import Path

import pytest

from bridge.adapters.opencode_config import (
    ASK_PATTERNS,
    TOOL_KEYS,
    BlueprintRefused,
    ConfigError,
    ask_overlay,
    build_launch_config,
    map_blueprint_tools,
    mode_refusal,
    opencode_exe,
    read_resolved_config,
    resolve_opencode_argv,
    write_instructions_file,
)

def arun(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        return asyncio.run(fn(*a, **kw))

    return wrapper


SECRET = "SECRET-MARKER-123"
ENV_MARK = "BRIDGE_TEST_ENV_MARKER"


def resolved(**extra):
    base = {
        "agent": {"build": {"model": "m", "permission": {}}, "plan": {"model": "m", "permission": {}}},
        "mcp": {"searx": {"type": "local"}},
        "plugin": [],
    }
    base.update(extra)
    return base


def test_ask_patterns_are_the_specs_thirteen():
    assert list(ASK_PATTERNS) == [
        "git push*", "git merge*", "git rebase*", "git pull*", "git reset --hard*", "*--force*",
        "*--no-verify*", "git commit*--amend*", "powershell*", "pwsh*", "cmd *", "cmd.exe *",
        "*Remove-Item*",
    ]
    assert set(ASK_PATTERNS.values()) == {"ask"}


def test_opencode_exe_resolves_npm_shim(tmp_path):
    shim = tmp_path / "opencode.cmd"
    shim.write_text("x")
    exe = tmp_path / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x")
    assert opencode_exe(str(shim)) == str(exe)
    assert resolve_opencode_argv(str(shim)) == [str(exe), "acp"]


def test_opencode_exe_plain_path_unchanged(tmp_path):
    assert opencode_exe("C:/tools/opencode.exe") == "C:/tools/opencode.exe"
    shim = tmp_path / "opencode.cmd"  # no node_modules beside it
    assert opencode_exe(str(shim)) == str(shim)


def _stub(code):
    return [sys.executable, "-c", code]


@arun
async def test_read_resolved_config_ok_with_banner(tmp_path):
    code = "print('banner text'); print('{\"agent\": {\"build\": {}}}')"
    got = await read_resolved_config(_stub(code), tmp_path)
    assert got == {"agent": {"build": {}}}


@arun
async def test_read_resolved_config_passes_env_and_cwd(tmp_path):
    code = (
        "import os, json; print(json.dumps({'v': os.environ.get('" + ENV_MARK + "'), 'cwd': os.getcwd()}))"
    )
    got = await read_resolved_config(_stub(code), tmp_path, env={**os.environ, ENV_MARK: "yes"})
    assert got["v"] == "yes"
    assert Path(got["cwd"]).resolve() == tmp_path.resolve()


@arun
async def test_read_resolved_config_nonzero_exit(tmp_path):
    code = f"import os,sys; print('{SECRET}'); sys.stderr.write('{SECRET} '+os.environ.get('{ENV_MARK}','')); sys.exit(3)"
    with pytest.raises(ConfigError) as ei:
        await read_resolved_config(_stub(code), tmp_path, env={**os.environ, ENV_MARK: "envvalue-xyz"})
    assert str(ei.value) == "opencode debug config failed (exit 3)"
    assert SECRET not in str(ei.value) and "envvalue-xyz" not in str(ei.value)


@pytest.mark.parametrize("out", ["[1, 2]", "no json at all", "{broken"])
@arun
async def test_read_resolved_config_not_object(tmp_path, out):
    code = f"print({SECRET!r}); print({out!r})"
    with pytest.raises(ConfigError) as ei:
        await read_resolved_config(_stub(code), tmp_path)
    assert str(ei.value) == "opencode debug config did not print a JSON object"
    assert SECRET not in str(ei.value)


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


@arun
async def test_read_resolved_config_timeout_kills_child(tmp_path):
    pidfile = tmp_path / "pid.txt"
    code = (
        "import os, sys, time\n"
        f"open({str(pidfile)!r}, 'w').write(str(os.getpid()))\n"
        f"print({SECRET!r}, flush=True)\n"
        "time.sleep(60)\n"
    )
    t0 = time.monotonic()
    with pytest.raises(ConfigError) as ei:
        await read_resolved_config(_stub(code), tmp_path, timeout=0.5)
    assert time.monotonic() - t0 < 10
    assert "timed out" in str(ei.value)
    assert SECRET not in str(ei.value)
    pid = int(pidfile.read_text())
    assert not _pid_alive(pid)


@pytest.mark.parametrize(
    "perm, expected",
    [
        (None, ASK_PATTERNS),
        ("allow", {"*": "allow", **ASK_PATTERNS}),
        ({"edit": "deny"}, ASK_PATTERNS),
        ({"bash": "allow"}, {"*": "allow", **ASK_PATTERNS}),
        ({"*": "deny"}, None),
        ({"bash": "ask"}, None),
        ({"bash": {"git *": "deny"}}, None),
        ("ask", None),
        ("deny", None),
        ({"searx_*": "deny"}, None),
    ],
)
def test_ask_overlay_cases(perm, expected):
    res = {} if perm is None else {"permission": perm}
    overlay, note = ask_overlay(res)
    if expected is None:
        assert overlay is None and note
    else:
        assert overlay == expected and note is None
        assert list(overlay)[0] == ("*" if "*" in expected else "git push*")


def test_map_tools_read_grep_glob():
    deny = map_blueprint_tools(["Read", "Grep", "Glob"], resolved())
    for k in ("read", "grep", "glob"):
        assert k not in deny
    for k in TOOL_KEYS:
        if k not in ("read", "grep", "glob"):
            assert deny[k] == "deny"
    assert deny["searx_*"] == "deny"
    assert set(deny.values()) == {"deny"}


@pytest.mark.parametrize(
    "tools, named",
    [
        (["Edit"], "Edit"),
        (["Edit", "Write", "MultiEdit"], "NotebookEdit"),
        (["mcp__searx__search"], "mcp__searx__search"),
        (["mcp__nope"], "mcp__nope"),
        (["Frobnicate"], "Frobnicate"),
    ],
)
def test_map_tools_refusals(tools, named):
    with pytest.raises(BlueprintRefused) as ei:
        map_blueprint_tools(tools, resolved())
    assert named in str(ei.value)


def test_map_tools_edit_group_complete_ok():
    deny = map_blueprint_tools(["Edit", "Write", "MultiEdit", "NotebookEdit"], resolved())
    assert "edit" not in deny


def test_map_tools_whole_mcp_server():
    assert "searx_*" not in map_blueprint_tools(["Read", "mcp__searx"], resolved())
    assert "searx_*" not in map_blueprint_tools(["Read", "mcp__searx__*"], resolved())


def test_mode_refusal_cases():
    assert mode_refusal(resolved(), "build") is None
    r = resolved(agent={"x": {"permission": {"edit": "allow"}}})
    assert "mode 'x' has its own permission or tool rules" == mode_refusal(r, "x")
    assert mode_refusal(resolved(agent={"x": {"tools": {"edit": True}}}), "x")
    assert mode_refusal(resolved(agent={"x": {"permission": "allow"}}), "x")
    assert mode_refusal(resolved(), "nope") == "mode 'nope' has no agent in your opencode config"


def test_write_instructions_file_idempotent(tmp_path):
    a = write_instructions_file(tmp_path, "hello ü")
    b = write_instructions_file(tmp_path, "hello ü")
    c = write_instructions_file(tmp_path, "other")
    assert a == b and a != c
    assert a.parent == tmp_path / "opencode" / "instructions"
    assert a.read_text(encoding="utf-8") == "hello ü"
    assert sorted(p.name for p in a.parent.iterdir()) == sorted([a.name, c.name])


def _build(res=None, **kw):
    args = dict(mode=None, instructions_path=None, tools=None, inherited=None, opencode_permission_set=False)
    args.update(kw)
    return build_launch_config(res if res is not None else resolved(), **args)


def test_launch_config_plain():
    lc = _build()
    assert lc.content == {"permission": {"bash": ASK_PATTERNS}}
    assert lc.restricted is False and lc.notes == []
    json.dumps(lc.content)


def test_launch_config_bash_denied_omits_asks():
    lc = _build(tools=["Read"])
    assert lc.content["permission"]["bash"] == "deny"
    assert lc.restricted is True


def test_launch_config_bash_listed_keeps_asks():
    lc = _build(tools=["Read", "Bash"])
    assert lc.content["permission"]["bash"] == ASK_PATTERNS
    assert lc.content["permission"]["edit"] == "deny"


@pytest.mark.parametrize(
    "kw, res",
    [
        ({"opencode_permission_set": True}, None),
        ({}, resolved(plugin=["some-plugin"])),
        ({"mode": "x"}, resolved(agent={"x": {"permission": {"edit": "allow"}}})),
    ],
)
def test_launch_config_refuses_restricted_with_plugins_or_env_permission(kw, res):
    with pytest.raises(BlueprintRefused):
        _build(res, tools=["Read"], **kw)


def test_launch_config_unrestricted_ignores_plugins_and_env_permission():
    lc = _build(resolved(plugin=["p"]), opencode_permission_set=True)
    assert lc.restricted is False


def test_launch_config_inherited_instructions_appended(tmp_path):
    ours = tmp_path / "x.md"
    lc = _build(instructions_path=ours, inherited=json.dumps({"instructions": ["a.md"]}))
    assert lc.content["instructions"] == ["a.md", str(ours)]
    assert lc.content["permission"]["bash"] == ASK_PATTERNS


def test_launch_config_instructions_without_inherited(tmp_path):
    ours = tmp_path / "x.md"
    assert _build(instructions_path=ours).content["instructions"] == [str(ours)]


def test_launch_config_inherited_permission_key_conflict_refused():
    inherited = json.dumps({"permission": {"edit": "allow"}})
    with pytest.raises(BlueprintRefused) as ei:
        _build(tools=["Read"], inherited=inherited)
    assert "edit" in str(ei.value)


def test_launch_config_inherited_bash_kept_with_note():
    inherited = json.dumps({"permission": {"bash": {"ls*": "allow"}}})
    lc = _build(inherited=inherited)
    assert lc.content["permission"]["bash"] == {"ls*": "allow"}
    assert any("bash" in n for n in lc.notes)


def test_launch_config_inherited_permission_string():
    inherited = json.dumps({"permission": "allow"})
    lc = _build(inherited=inherited)
    assert lc.content["permission"] == "allow"
    assert lc.notes
    with pytest.raises(BlueprintRefused) as ei:
        _build(tools=["Read"], inherited=inherited)
    assert "permission" in str(ei.value)


@pytest.mark.parametrize("inherited", ["not json", "[1]"])
def test_launch_config_inherited_invalid_refused(inherited):
    with pytest.raises(ConfigError) as ei:
        _build(inherited=inherited)
    assert inherited not in str(ei.value)


def test_launch_config_restricted_checks_default_agent():
    r = resolved(default_agent="custom", agent={"custom": {"permission": {"edit": "allow"}}})
    with pytest.raises(BlueprintRefused, match="custom"):
        _build(r, tools=["Read"])


def test_launch_config_restricted_default_agent_without_rules_sets_open_mode():
    r = resolved(default_agent="open", agent={"open": {"permission": {}}})
    lc = _build(r, tools=["Read"])
    assert lc.restricted is True and lc.open_mode == "open"


def test_launch_config_restricted_without_default_agent_sets_build():
    lc = _build(tools=["Read"])
    assert lc.open_mode == "build"


@pytest.mark.parametrize("bad", [5, ["build"], {"x": 1}, True])
def test_launch_config_restricted_malformed_default_agent_refused(bad):
    with pytest.raises(BlueprintRefused, match="default_agent"):
        _build(resolved(default_agent=bad), tools=["Read"])


def test_launch_config_restricted_with_mode_has_no_open_mode():
    lc = _build(resolved(default_agent="custom"), tools=["Read"], mode="plan")
    assert lc.open_mode is None


def test_launch_config_unrestricted_ignores_default_agent():
    r = resolved(default_agent="custom", agent={"custom": {"permission": {"edit": "allow"}}})
    lc = _build(r)
    assert lc.restricted is False and lc.open_mode is None


def test_write_instructions_file_skips_existing_same_content(tmp_path, monkeypatch):
    first = write_instructions_file(tmp_path, "keep me")

    def locked(*args, **kwargs):
        raise PermissionError(13, "The process cannot access the file")

    monkeypatch.setattr("bridge.adapters.opencode_config.os.replace", locked)
    assert write_instructions_file(tmp_path, "keep me") == first
    assert first.read_text(encoding="utf-8") == "keep me"
    assert [p.name for p in first.parent.iterdir()] == [first.name]


def test_write_instructions_file_rewrites_damaged_file(tmp_path):
    path = write_instructions_file(tmp_path, "intact")
    path.write_text("damaged", encoding="utf-8")
    assert write_instructions_file(tmp_path, "intact") == path
    assert path.read_text(encoding="utf-8") == "intact"
