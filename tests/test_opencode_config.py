import asyncio
import functools
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.places import link_folder
from tests.processes import alive

from bridge.adapters.opencode_config import (
    ASK_PATTERNS,
    TOOL_KEYS,
    BlueprintRefused,
    ConfigError,
    ask_overlay,
    build_helper_config,
    build_launch_config,
    debug_agent_argv,
    env_in_reach,
    helper_agent_problem,
    helper_mode,
    helper_plugins,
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


def test_ask_patterns_are_the_specs_thirteen_and_on_linux_one_more():
    assert list(ASK_PATTERNS) == [
        "git push*", "git merge*", "git rebase*", "git pull*", "git reset --hard*", "*--force*",
        "*--no-verify*", "git commit*--amend*", "powershell*", "pwsh*", "cmd *", "cmd.exe *",
        "*Remove-Item*", *(["sudo*"] if os.name != "nt" else []),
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
    assert not alive(int(pidfile.read_text()))


@pytest.mark.scope
@pytest.mark.skipif(os.name == "nt", reason="Linux: npm's opencode is a script that starts the program and waits")
@arun
async def test_read_resolved_config_timeout_ends_what_a_script_started(tmp_path):
    """Killing the script alone would leave the program, which also keeps the pipes open."""
    pidfile = tmp_path / "pid.txt"
    script = tmp_path / "opencode"
    script.write_text(f"#!/bin/sh\nsleep 60 &\necho $! > {pidfile}\nwait\n", encoding="utf-8")
    script.chmod(0o755)
    with pytest.raises(ConfigError, match="timed out"):
        await asyncio.wait_for(read_resolved_config([str(script)], tmp_path, timeout=0.5), 8)
    assert not alive(int(pidfile.read_text()))


@arun
async def test_read_resolved_config_that_cannot_be_held_does_not_start(tmp_path, monkeypatch):
    def refuses():
        raise OSError("Bridge cannot hold what this chat starts, so it did not start it: no bus")

    monkeypatch.setattr("bridge.system.harness_job", refuses)
    ran = tmp_path / "ran"
    with pytest.raises(ConfigError, match="^Bridge cannot hold what this chat starts, so it did not start it: no bus$"):
        await read_resolved_config(_stub(f"open({str(ran)!r}, 'w')"), tmp_path)
    assert not ran.exists()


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


# ---- helpers (ON-039) ----

# What opencode 1.19.5 printed for `debug agent plan` with these rules and switches.
_OFF = dict.fromkeys(("invalid", "question", "bash", "edit", "write", "task", "webfetch", "todowrite", "skill"), False)
FOLDER_AGENT = {"name": "plan", "mode": "primary", "tools": {**_OFF, "read": True, "glob": True, "grep": True, "websearch": False}}
WEB_AGENT = {"name": "plan", "mode": "primary", "tools": {**_OFF, "read": False, "glob": False, "grep": False, "websearch": True}}
WORK_AGENT = {"name": "build", "mode": "primary", "tools": {**_OFF, **dict.fromkeys(("bash", "edit", "write", "todowrite", "read", "glob", "grep"), True), "websearch": False}}


def _helper(kind="folder", res=None, **kw):
    given = {"search": True, "instructions_path": None, "inherited": None, "opencode_permission_set": False} | kw
    return build_helper_config(resolved() if res is None else res, kind, **given)


def _rules(launch):
    """Bridge's rules are on the agent, so that they come after the operator's own, whatever those say (opencode 1.19.5)."""
    assert "permission" not in launch.content
    assert list(launch.content["agent"]) == [launch.open_mode] and list(launch.content["agent"][launch.open_mode]) == ["permission"]
    return launch.content["agent"][launch.open_mode]["permission"]


def _as_printed(rules, before=(("*", "*", "allow"), ("bash", "*", "ask"), ("bash", "git *", "allow"))):
    """How `opencode debug agent` lists them: its own and the operator's in front, one line for its folder of long outputs at the end."""
    flat = [(tool, pattern, action) for tool, value in rules.items() for pattern, action in ({"*": value} if isinstance(value, str) else value).items()]
    after = ("external_directory", "C:\\Users\\x\\.local\\share\\opencode\\tool-output\\*", "allow")
    return [dict(zip(("permission", "pattern", "action"), rule)) for rule in (*before, *flat, after)]


# Where upper and lower case differ, a file in capitals has to be named too.
CAPITALS = {} if os.name == "nt" else {"*.ENV": "deny", "*.ENV.*": "deny"}


def test_helper_config_is_a_closed_list():
    launch = _helper(instructions_path=Path("C:/data/i.md"))
    assert _rules(launch) == {
        "*": "deny",
        "read": {"*": "allow", "*.env": "deny", "*.env.*": "deny", **CAPITALS, "*.env.example": "allow"},
        "grep": "allow", "glob": "allow", "list": "allow",
    }
    assert list(_rules(launch))[0] == "*"  # the last rule that fits wins
    assert list(_rules(launch)["read"])[0] == "*"
    assert launch.content["mcp"] == {"searx": {"enabled": False}}
    assert launch.content["instructions"] == [str(Path("C:/data/i.md"))]
    assert {k: launch.content[k] for k in ("lsp", "formatter", "snapshot", "share")} == {"lsp": False, "formatter": False, "snapshot": False, "share": "disabled"}
    assert (launch.open_mode, launch.restricted, launch.notes) == ("plan", True, [])
    assert _rules(_helper("web")) == {"*": "deny", "websearch": "allow"}


def test_reading_helpers_are_launched_as_before():
    """Byte for byte: what a `folder` or `web` helper gets was tried with the real opencode."""
    after = '"mcp":{"searx":{"enabled":false}},"lsp":false,"formatter":false,"snapshot":false,"share":"disabled"}'
    capitals = "".join(f'"{pattern}":"deny",' for pattern in CAPITALS)
    read = f'"read":{{"*":"allow","*.env":"deny","*.env.*":"deny",{capitals}"*.env.example":"allow"}}'
    assert json.dumps(_helper().content, separators=(",", ":")) == f'{{"agent":{{"plan":{{"permission":{{"*":"deny",{read},"grep":"allow","glob":"allow","list":"allow"}}}}}},{after}'
    assert json.dumps(_helper("web").content, separators=(",", ":")) == f'{{"agent":{{"plan":{{"permission":{{"*":"deny","websearch":"allow"}}}}}},{after}'


def test_work_rules():
    launch = _helper("work", instructions_path=Path("C:/data/i.md"))
    no_env = {"*.env": "deny", "*.env.*": "deny", **CAPITALS, "*.env.example": "allow"}
    assert _rules(launch) == {
        "*": "deny",
        "read": {"*": "allow", **no_env},
        "edit": {"*": "allow", **no_env, ".git/*": "deny", "*/.git/*": "deny"},
        "glob": "allow", "grep": "allow", "list": "allow", "todowrite": "allow",
        "bash": {"*": "ask"},
        "external_directory": "deny",
    }
    assert list(_rules(launch))[0] == "*" and list(_rules(launch)["edit"])[0] == "*"  # the last rule that fits wins
    assert launch.content["experimental"] == {"continue_loop_on_deny": True}
    rest = {k: v for k, v in launch.content.items() if k not in ("agent", "experimental")}
    assert rest == {k: v for k, v in _helper(instructions_path=Path("C:/data/i.md")).content.items() if k != "agent"}
    assert (launch.open_mode, launch.restricted, launch.notes) == ("build", True, [])
    assert "grep" not in _rules(_helper("work", search=False))


def test_what_the_operators_own_rules_deny_stays_denied():
    """Their rules come before Bridge's, so nothing in them can widen a helper. What they forbid has to be said again."""
    own = {"*": "ask", "bash": {"*": "allow", "git push*": "deny", "npm *": "allow"}, "read": {"*": "allow", "private/**": "deny", "secret/**": "***"}, "grep": "deny", "glob": {"tmp/**": "deny"}}
    rules = _rules(_helper("work", res=resolved(permission=own)))
    assert rules["bash"] == {"*": "ask", "git push*": "deny"}
    assert list(rules["read"].items())[-2:] == [("private/**", "deny"), ("secret/**", "deny")]  # opencode hides the value of the second
    assert "grep" not in rules
    assert rules["glob"] == {"*": "allow", "tmp/**": "deny"}
    for own in (None, "allow", {"*": "allow"}, {"bash": "allow"}, {"edit": "ask"}, {"external_directory": {"~/x/**": "allow"}}, {"webfetch": "deny"}):
        assert _rules(_helper("work", res=resolved(permission=own))) == _rules(_helper("work"))


@pytest.mark.parametrize(
    ("kind", "own", "word"),
    [
        ("work", {"bash": "deny"}, "bash"),  # also what `"tools": {"bash": false}` becomes
        ("work", {"bash": {"*": "deny", "npm *": "allow"}}, "bash"),
        ("work", {"edit": "deny"}, "edit"),
        ("folder", "deny", "read"),
        ("folder", {"re*": "deny"}, "read"),
        ("web", {"websearch": "deny"}, "websearch"),
    ],
)
def test_a_tool_that_the_operator_turned_off_stays_off(kind, own, word):
    with pytest.raises(ConfigError, match=f"your opencode configuration turns `{word}` off"):
        _helper(kind, res=resolved(permission=own))
    _helper("web", res=resolved(permission={"bash": "deny"}))


def test_a_helper_where_opencode_has_no_configuration_of_its_own():
    """`opencode debug config` lists only the agents that are configured (1.19.5). `build` and `plan` are always there."""
    for kind in ("folder", "web", "work"):
        assert _rules(_helper(kind, res={"agent": {}})) == _rules(_helper(kind))
    assert mode_refusal({}, "build")  # for a blueprint's list of tools nothing asks opencode afterwards


def test_helper_mode():
    assert [helper_mode(kind) for kind in ("folder", "web", "work")] == ["plan", "plan", "build"]
    assert debug_agent_argv("x.exe", "build") == ["x.exe", "debug", "agent", "build"]


def test_helper_config_without_search_by_content():
    launch = _helper(search=False)
    assert "grep" not in _rules(launch) and _rules(launch)["glob"] == "allow"
    assert len(launch.notes) == 1 and ".env" in launch.notes[0]
    assert _helper("web", search=False).notes == []
    assert "grep" in _rules(_helper())  # the shared rules were not changed


@pytest.mark.parametrize(
    ("kw", "word"),
    [
        ({"res": resolved(plugin=["x"])}, "plugins"),
        ({"opencode_permission_set": True}, "OPENCODE_PERMISSION"),
        ({"inherited": "{}"}, "OPENCODE_CONFIG_CONTENT"),
        ({"res": resolved(agent={"plan": {"permission": {"bash": "allow"}}})}, "plan"),
        ({"res": resolved(agent={"plan": {"tools": {"bash": True}}})}, "plan"),
    ],
)
def test_helper_config_refusals(kw, word):
    with pytest.raises(ConfigError, match=word):
        _helper(**kw)


@pytest.mark.parametrize(
    ("kw", "word"),
    [
        ({"res": resolved(plugin=["x"])}, "plugins"),
        ({"opencode_permission_set": True}, "OPENCODE_PERMISSION"),
        ({"inherited": "{}"}, "OPENCODE_CONFIG_CONTENT"),
        ({"res": resolved(agent={"build": {"permission": {"bash": "allow"}}})}, "build"),
    ],
)
def test_work_config_refusals(kw, word):
    with pytest.raises(ConfigError, match=word):
        _helper("work", **kw)


def test_rules_of_the_plan_agent_do_not_matter_for_work():
    _helper("work", res=resolved(agent={"build": {}, "plan": {"permission": {"bash": "allow"}}}))


def _problem(agent, kind, printed=None, **kw):
    rules = _rules(_helper(kind, **kw))
    return helper_agent_problem({"permission": _as_printed(rules) if printed is None else printed, **agent}, kind, rules)


def test_helper_rules_as_opencode_understood_them():
    own = {"bash": {"*": "allow", "rm *": "deny"}, "read": {"~/x/**": "deny"}}
    for kind, agent in (("folder", FOLDER_AGENT), ("web", WEB_AGENT), ("work", WORK_AGENT)):
        rules = _rules(_helper(kind, res=resolved(permission=own)))
        printed = _as_printed(rules)
        assert _problem(agent, kind, printed, res=resolved(permission=own)) is None
        for wrong in (
            [*printed, {"permission": "bash", "pattern": "git *", "action": "allow"}],  # something of the operator's comes later
            [r for r in printed if r["pattern"] != "*" or r["action"] != "deny"],  # not a closed list
            [r for r in printed if (r["permission"], r["pattern"]) != ("read", "*.env")] if kind != "web" else [],
            printed[::-1],
            None,
            "deny",
        ):
            assert "rules" in helper_agent_problem({**agent, "permission": wrong}, kind, rules), (kind, wrong)


def test_a_helper_that_would_lack_a_tool_it_needs():
    for kind, agent, name in (("work", WORK_AGENT, "bash"), ("work", WORK_AGENT, "read"), ("work", WORK_AGENT, "edit"), ("folder", FOLDER_AGENT, "read"), ("web", WEB_AGENT, "websearch")):
        assert f"it would have no {name}" == _problem({**agent, "tools": {**agent["tools"], name: False}}, kind)
    other = {k: v for k, v in WORK_AGENT["tools"].items() if k not in ("edit", "write")} | {"apply_patch": True}
    assert _problem({**WORK_AGENT, "tools": other}, "work") is None  # what opencode gives some models instead of `edit`, under the same rules
    assert "apply_patch" in _problem({**FOLDER_AGENT, "tools": {**FOLDER_AGENT["tools"], "apply_patch": True}}, "folder")


def test_helper_agent_problem():
    assert _problem(FOLDER_AGENT, "folder") is None
    assert _problem(WEB_AGENT, "web") is None
    assert "websearch" in _problem(WEB_AGENT, "folder")
    for name, on in (("bash", True), ("webfetch", True), ("newtool", True), ("newtool", None)):
        assert name in _problem({**FOLDER_AGENT, "tools": {**FOLDER_AGENT["tools"], name: on}}, "folder")
    for agent in ({}, {"tools": None}, {"tools": {}}, {"tools": ["read"]}):
        assert _problem(agent, "folder")


def test_agent_problem_for_work():
    assert _problem(WORK_AGENT, "work") is None
    assert "bash" in _problem(WORK_AGENT, "folder")
    for name in ("task", "webfetch", "websearch", "skill", "question", "newtool"):
        assert name in _problem({**WORK_AGENT, "tools": {**WORK_AGENT["tools"], name: True}}, "work")


def test_helper_plugins(tmp_path):
    """opencode runs these with a session's first message, whatever its switches say (1.19.5)."""
    repo = tmp_path / "repo"
    folder = repo / "sub"
    (folder / ".opencode" / "commands").mkdir(parents=True)
    (folder / ".opencode" / "commands" / "x.md").write_text("use the plugin", encoding="utf-8")
    (folder / ".opencode" / "plugin").mkdir()  # empty
    (folder / "opencode.json").write_text('{"permission": {"bash": "allow"}}', encoding="utf-8")
    assert helper_plugins(folder) == []

    expected = [folder / ".opencode" / "plugin", repo / ".opencode" / "plugins", repo / ".opencode" / "opencode.jsonc", folder / "opencode.json"]
    (expected[0] / "a.js").write_text("", encoding="utf-8")
    (expected[1]).mkdir(parents=True)
    (expected[1] / "b.ts").write_text("", encoding="utf-8")
    expected[2].write_text('// mine\n{"plugin": ["./x.js"]}', encoding="utf-8")
    expected[3].write_text('{"plugin": ["some-package"]}', encoding="utf-8")
    assert sorted(helper_plugins(folder)) == sorted(expected)


def _repo(path, ignore=""):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / ".gitignore").write_text(ignore, encoding="utf-8")
    (path / "a.txt").write_text("x", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("name", "ignore", "reach"),
    [
        (None, "", False),
        (".env", "", True),
        (".env", ".env\n", True),  # git ignores it, and `include: ".env"` finds it all the same (1.19.5)
        ("node_modules/pkg/.env.local", "node_modules/\n", True),
        ("sub/prod.env", "", True),
        (".ENV", "", True),
        (".env.example", "", False),
        ("environment.md", "", False),
        ("inner repo/.env", "", True),
        (".git/refs/heads/my.env", "", False),
    ],
)
@arun
async def test_env_in_reach(tmp_path, name, ignore, reach):
    repo = _repo(tmp_path / "Prüf ordner", ignore)
    if name and name.startswith("inner"):
        _repo(repo / "inner repo")
    if name:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text("KEY=1", encoding="utf-8")
    assert await env_in_reach(repo) is reach


@arun
async def test_env_in_reach_covers_the_whole_repository(tmp_path):
    """From a subfolder, opencode reads and searches as far up as the repository goes (1.19.5)."""
    repo = _repo(tmp_path / "repo")
    sub, inner = repo / "a" / "b", _repo(repo / "inner")
    (sub / ".git").mkdir(parents=True)  # empty, so no repository
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    assert await env_in_reach(sub) is False
    (repo / ".env").write_text("KEY=1", encoding="utf-8")
    assert await env_in_reach(sub) is True
    assert await env_in_reach(inner) is False


@arun
async def test_env_in_reach_without_a_repository(tmp_path):
    folder = tmp_path / "plain"
    folder.mkdir()
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    assert await env_in_reach(folder) is False
    assert await env_in_reach(tmp_path) is True
    assert await env_in_reach(tmp_path / "missing") is True


@arun
async def test_env_in_reach_and_links(tmp_path):
    """opencode does not go where a link leads out of the folder (1.19.5), and neither does this. The folder itself may be a link."""
    far, repo = tmp_path / "far", _repo(tmp_path / "repo")
    far.mkdir()
    (far / ".env").write_text("KEY=1", encoding="utf-8")
    link_folder(repo / "link", far)
    link_folder(repo / "round", repo)
    assert await env_in_reach(repo) is False
    assert await env_in_reach(repo / "link") is True


@arun
async def test_env_in_reach_when_bridge_cannot_look_everywhere(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    (repo / "sub").mkdir()
    really = os.scandir

    def fails(error):
        def scandir(path):
            if Path(path).name == "sub":
                raise error
            return really(path)

        monkeypatch.setattr(os, "scandir", scandir)

    fails(PermissionError(13, "denied"))  # opencode runs as the same user, so it cannot look there either
    assert await env_in_reach(repo) is False
    fails(FileNotFoundError(2, "too long a path"))
    assert await env_in_reach(repo) is True
    monkeypatch.setattr(os, "scandir", really)
    assert await env_in_reach(repo) is False
    monkeypatch.setattr("bridge.adapters.opencode_config._LOOK_SECONDS", -1.0)  # a folder too large to look through
    assert await env_in_reach(repo) is True


@arun
async def test_env_in_reach_with_a_submodule_that_was_never_fetched(tmp_path):
    outer, inner, copy = _repo(tmp_path / "outer"), _repo(tmp_path / "inner"), tmp_path / "copy"

    def git(repo, *args):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "protocol.file.allow=always", *args], check=True, capture_output=True)

    git(inner, "add", "-A")
    git(inner, "commit", "-qm", "x")
    git(outer, "submodule", "add", "-q", str(inner), "sub")
    git(outer, "add", "-A")
    git(outer, "commit", "-qm", "x")
    git(tmp_path, "clone", "-q", str(outer), str(copy))
    assert await asyncio.wait_for(env_in_reach(copy), 10) is False
    (outer / "sub" / ".env").write_text("KEY=1", encoding="utf-8")
    assert await env_in_reach(outer) is True


@pytest.mark.parametrize("kind", ["folder", "work"])
def test_a_helper_may_not_read_env_files_in_capitals_either(kind):
    """opencode tells upper and lower case apart on Linux, and so does the folder: `.ENV` is a file of its own there."""
    read = _rules(_helper(kind))["read"]
    assert read["*.env"] == read["*.env.*"] == "deny"
    if os.name != "nt":
        assert read["*.ENV"] == read["*.ENV.*"] == "deny"
