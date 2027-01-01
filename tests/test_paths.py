from __future__ import annotations

import json
import os

import pytest

from bridge.paths import load_settings, save_settings


def test_load_settings_returns_stage2_defaults_when_missing(tmp_path):
    settings = load_settings(tmp_path)
    assert settings["hidden_commands"] == {"claude": [], "agy": []}
    assert settings["default_harness"] == "claude"
    assert settings["saved_folders"] == []
    assert settings["file_openers"] == {
        "default": "vscode",
        "by_extension": {
            ".txt": "notepad",
            ".py": "vscode",
            ".md": "vscode",
        },
    }
    assert settings["show_statusline"] is True
    assert settings["monthly_spend_cap"] is None
    assert settings["model_aliases"] == {}


def test_load_settings_merges_legacy_stage1_file_with_stage2_defaults(tmp_path):
    (tmp_path / "settings.json").write_text(
        json.dumps({"default_harness": "agy", "hidden_commands": {"claude": ["/foo"]}}),
        encoding="utf-8",
    )
    settings = load_settings(tmp_path)
    assert settings["default_harness"] == "agy"
    assert settings["hidden_commands"] == {"claude": ["/foo"], "agy": []}
    assert settings["saved_folders"] == []
    assert settings["file_openers"]["default"] == "vscode"
    assert settings["file_openers"]["by_extension"][".txt"] == "notepad"
    assert settings["show_statusline"] is True
    assert settings["monthly_spend_cap"] is None
    assert settings["model_aliases"] == {}


def test_save_settings_merges_and_persists_atomically(tmp_path):
    data_dir = tmp_path / "nested" / "app"
    saved1 = save_settings(
        data_dir,
        {
            "saved_folders": [
                {"path": r"E:\dev\bridge", "collapsed": False},
                {"path": r"E:\dev\demoapp", "collapsed": True},
            ],
            "show_statusline": False,
            "monthly_spend_cap": 1600,
        },
    )
    assert (data_dir / "settings.json").is_file()
    assert not (data_dir / "settings.json.tmp").exists()
    assert saved1["show_statusline"] is False
    assert saved1["monthly_spend_cap"] == 1600.0
    assert len(saved1["saved_folders"]) == 2
    assert saved1["file_openers"]["default"] == "vscode"

    # Subsequent partial patch preserves previous fields
    saved2 = save_settings(
        data_dir,
        {
            "file_openers": {
                "default": "notepad",
                "by_extension": {"TXT": "vscode", ".log": ["C:\\Tools\\ed.exe", "{path}"]},
            }
        },
    )
    assert saved2["show_statusline"] is False
    assert saved2["monthly_spend_cap"] == 1600.0
    assert len(saved2["saved_folders"]) == 2
    assert saved2["file_openers"] == {
        "default": "notepad",
        "by_extension": {
            ".txt": "vscode",
            ".log": ["C:\\Tools\\ed.exe", "{path}"],
        },
    }

    # Reloading preserves removed default extensions (e.g. .py and .md were removed)
    reloaded = load_settings(data_dir)
    assert reloaded == saved2


@pytest.mark.skipif(os.name == "nt", reason="Linux: upper and lower case are two folders")
def test_saved_folders_that_differ_only_in_case_are_two_on_linux(tmp_path):
    asked = ["/home/op/dev/bridge", "/home/op/dev/bridge/", "/home/op/dev/Bridge"]
    saved = save_settings(tmp_path, {"saved_folders": [{"path": path, "collapsed": False} for path in asked]})
    assert [f["path"] for f in saved["saved_folders"]] == ["/home/op/dev/bridge", "/home/op/dev/Bridge"]


@pytest.mark.skipif(os.name != "nt", reason="Windows: upper and lower case are one folder")
def test_save_settings_deduplicates_saved_folders_case_insensitively(tmp_path):
    saved = save_settings(
        tmp_path,
        {
            "saved_folders": [
                {"path": r"E:\dev\bridge", "collapsed": False},
                {"path": "e:\\dev\\bridge\\", "collapsed": True},
                {"path": r"E:\dev\beta-app", "collapsed": True},
            ]
        },
    )
    assert saved["saved_folders"] == [
        {"path": r"E:\dev\bridge", "collapsed": False},
        {"path": r"E:\dev\beta-app", "collapsed": True},
    ]


def test_save_settings_allows_clearing_monthly_cap(tmp_path):
    save_settings(tmp_path, {"monthly_spend_cap": 500.5})
    cleared = save_settings(tmp_path, {"monthly_spend_cap": None})
    assert cleared["monthly_spend_cap"] is None
    assert load_settings(tmp_path)["monthly_spend_cap"] is None


@pytest.mark.parametrize(
    "bad_patch",
    [
        {"show_statusline": "yes"},
        {"monthly_spend_cap": -10},
        {"monthly_spend_cap": 0},
        {"monthly_spend_cap": True},
        {"monthly_spend_cap": "abc"},
        {"saved_folders": "not-a-list"},
        {"saved_folders": [{"path": "", "collapsed": False}]},
        {"file_openers": {"default": "unknown_editor"}},
        {"file_openers": {"default": []}},
        {"file_openers": {"by_extension": {".": "vscode"}}},
        {"file_openers": {"by_extension": {".txt": "bad_preset"}}},
        {"default_harness": ""},
        {"model_aliases": "not-a-dict"},
        {"model_aliases": {"opus": ""}},
        {"model_aliases": {"": "Opus"}},
        {"model_aliases": {"opus": 123}},
    ],
)
def test_save_settings_rejects_invalid_values(tmp_path, bad_patch):
    with pytest.raises(ValueError):
        save_settings(tmp_path, bad_patch)
    assert not (tmp_path / "settings.json").exists()


def test_the_worker_of_new_chats(tmp_path):
    assert load_settings(tmp_path)["new_chat_worker"] is None
    worker = {"harness": "opencode", "model": "opencode-go/deepseek-v4.1-flash", "effort": "high", "reviewer": None}
    assert save_settings(tmp_path, {"new_chat_worker": worker})["new_chat_worker"] == worker == load_settings(tmp_path)["new_chat_worker"]
    assert save_settings(tmp_path, {"new_chat_worker": {**worker, "effort": "", "extra": 1}})["new_chat_worker"] == {**worker, "effort": None}
    for wrong in ("deepseek", {"harness": "opencode"}, {**worker, "model": " "}, {**worker, "effort": 3}, [worker]):
        with pytest.raises(ValueError, match="new_chat_worker"):
            save_settings(tmp_path, {"new_chat_worker": wrong})
        assert load_settings(tmp_path)["new_chat_worker"] == {**worker, "effort": None}
    assert save_settings(tmp_path, {"new_chat_worker": None})["new_chat_worker"] is None
    (tmp_path / "settings.json").write_text(json.dumps({"new_chat_worker": {"model": 1}, "show_statusline": False}), encoding="utf-8")
    assert (load_settings(tmp_path)["new_chat_worker"], load_settings(tmp_path)["show_statusline"]) == (None, False)


def test_a_setting_with_a_reviewer(tmp_path):
    worker = {"harness": "opencode", "model": "opencode-go/deepseek-v4.1-flash", "effort": None}
    reviewer = {"model": "opencode-go/glm-5.3", "effort": None}
    assert save_settings(tmp_path, {"new_chat_worker": {**worker, "reviewer": reviewer}})["new_chat_worker"] == {**worker, "reviewer": reviewer} == load_settings(tmp_path)["new_chat_worker"]
    for wrong in ("glm", {"effort": "high"}, {"model": 3}, {**reviewer, "effort": 3}, {"model": worker["model"]}):  # the last is the worker itself
        with pytest.raises(ValueError, match="new_chat_worker"):
            save_settings(tmp_path, {"new_chat_worker": {**worker, "reviewer": wrong}})
        (tmp_path / "settings.json").write_text(json.dumps({"new_chat_worker": {**worker, "reviewer": wrong}}), encoding="utf-8")
        assert load_settings(tmp_path)["new_chat_worker"] == {**worker, "reviewer": None}  # nobody to review, and the worker counts
    (tmp_path / "settings.json").write_text(json.dumps({"new_chat_worker": worker}), encoding="utf-8")
    assert load_settings(tmp_path)["new_chat_worker"] == {**worker, "reviewer": None}


def test_save_settings_persists_model_aliases(tmp_path):
    saved = save_settings(
        tmp_path,
        {"model_aliases": {" opus ": " Opus 5.5 ", "gemini-4-hydrogen": "Hydrogen"}},
    )
    assert saved["model_aliases"] == {
        "opus": "Opus 5.5",
        "gemini-4-hydrogen": "Hydrogen",
    }
    assert load_settings(tmp_path)["model_aliases"] == saved["model_aliases"]


def test_nothing_is_asked_about_other_computers_until_the_operator_says_so(tmp_path):
    settings = load_settings(tmp_path)
    assert (settings["look_for_updates"], settings["other_computer"]) == (False, "")
    assert save_settings(tmp_path, {"look_for_updates": True})["look_for_updates"] is True
    assert load_settings(tmp_path)["look_for_updates"] is True
    for wrong in ("yes", 1, None):
        with pytest.raises(ValueError, match="look_for_updates"):
            save_settings(tmp_path, {"look_for_updates": wrong})
    for address in ("desk", "me@192.0.2.7", "me@desk-2.example.com", "fe80::1", "_x", ""):
        assert save_settings(tmp_path, {"other_computer": f" {address} "})["other_computer"] == address == load_settings(tmp_path)["other_computer"]


def test_the_other_computers_address_cannot_be_an_option_or_a_command(tmp_path):
    """It becomes an argument of ssh."""
    save_settings(tmp_path, {"other_computer": "me@desk"})
    for wrong in ("-oProxyCommand=calc", "a b", "a;b", "a\nb", "$(b)", "@desk", "a/b", "a" * 300, 5, None):
        with pytest.raises(ValueError, match="other_computer"):
            save_settings(tmp_path, {"other_computer": wrong})
        assert load_settings(tmp_path)["other_computer"] == "me@desk"
    (tmp_path / "settings.json").write_text(json.dumps({"other_computer": "-oProxyCommand=calc", "look_for_updates": "yes"}), encoding="utf-8")
    assert (load_settings(tmp_path)["other_computer"], load_settings(tmp_path)["look_for_updates"]) == ("", False)


def test_the_order_of_the_backlogs_sections(tmp_path):
    """The one without a name is General (ON-048)."""
    assert load_settings(tmp_path)["backlog_order"] == []
    save_settings(tmp_path, {"saved_folders": [{"path": "/dev/a"}, {"path": "/dev/b"}]})
    saved = save_settings(tmp_path, {"backlog_order": ["/dev/b", "", "outside:sort:", "/dev/b"]})
    assert saved["backlog_order"] == ["/dev/b", "", "outside:sort:"] == load_settings(tmp_path)["backlog_order"]
    assert [f["path"] for f in saved["saved_folders"]] == ["/dev/a", "/dev/b"]  # the sidebar has its own
    for wrong in ("/dev/b", ["/dev/b", 5], None, {"a": 1}):
        with pytest.raises(ValueError, match="backlog_order"):
            save_settings(tmp_path, {"backlog_order": wrong})
    (tmp_path / "settings.json").write_text(json.dumps({"backlog_order": ["/dev/b", 5, "/dev/a"]}), encoding="utf-8")
    assert load_settings(tmp_path)["backlog_order"] == ["/dev/b", "/dev/a"]
    (tmp_path / "settings.json").write_text(json.dumps({"backlog_order": "x"}), encoding="utf-8")
    assert load_settings(tmp_path)["backlog_order"] == []


def test_the_task_source(tmp_path):
    default = {"on": False, "kind": "vikunja", "place": "", "left_out": [], "first_line": "Take {source} task {key}."}
    assert load_settings(tmp_path)["task_source"] == default
    save_settings(tmp_path, {"task_source": {"on": True}})
    saved = save_settings(tmp_path, {"task_source": {"place": "3", "first_line": " Take task {key}.\nThen say so. "}})
    assert saved["task_source"] == {"on": True, "kind": "vikunja", "place": "3", "left_out": [], "first_line": "Take task {key}.\nThen say so."}
    assert save_settings(tmp_path, {"task_source": {"left_out": [" 4", "5", "4"]}})["task_source"]["left_out"] == ["4", "5"]
    assert save_settings(tmp_path, {"task_source": {"on": False}})["task_source"]["left_out"] == ["4", "5"]
    assert save_settings(tmp_path, {"task_source": {"first_line": " "}})["task_source"]["first_line"] == default["first_line"]
    for wrong, said in [
        ({"kind": "jira"}, "Bridge knows no task source called 'jira'."),
        ({"first_line": "x" * 501}, "The first line of a prompt can have 500 characters at most."),
        ({"on": "yes"}, "task_source.on"),
        ({"place": 3}, "task_source.place"),
        ({"left_out": "4"}, "task_source.left_out"),
        ({"left_out": ["4", 5]}, "task_source.left_out"),
        ("vikunja", "task_source must be an object"),
    ]:
        with pytest.raises(ValueError) as problem:
            save_settings(tmp_path, {"task_source": wrong})
        assert said in str(problem.value)
    (tmp_path / "settings.json").write_text(json.dumps({"task_source": {"on": True, "kind": "jira", "place": 3, "left_out": [4, "5"], "first_line": "Go"}}), encoding="utf-8")
    assert load_settings(tmp_path)["task_source"] == {"on": False, "kind": "vikunja", "place": "", "left_out": ["5"], "first_line": "Go"}  # one that only a newer Bridge knows is off here


def test_where_a_triage_starts(tmp_path):
    """Folder, model, effort and mode of the triage chat, as the operator chose them the first time (ON-047)."""
    empty = {"harness": "", "folder": "", "model": "", "effort": "", "mode": ""}
    assert load_settings(tmp_path)["triage"] == empty
    chosen = {"harness": "claude", "folder": " /home/me/dev/fleet ", "model": "opus", "effort": "high", "mode": "auto"}
    assert save_settings(tmp_path, {"triage": chosen})["triage"] == {**chosen, "folder": "/home/me/dev/fleet"}
    assert save_settings(tmp_path, {"triage": {"effort": ""}})["triage"] == {**chosen, "folder": "/home/me/dev/fleet", "effort": ""}
    for wrong, said in (("opus", "triage must be an object"), ({"model": 3}, "triage.model must be a string"), ({"folder": None}, "triage.folder must be a string")):
        with pytest.raises(ValueError, match=said):
            save_settings(tmp_path, {"triage": wrong})
    (tmp_path / "settings.json").write_text(json.dumps({"triage": {"folder": "/p", "model": 3, "more": "x"}}), encoding="utf-8")
    assert load_settings(tmp_path)["triage"] == {**empty, "folder": "/p"}


def test_how_the_backlog_is_shown(tmp_path):
    """By folder, or in the order of the last triage (ON-047). The page has a new address at each start, so it cannot keep this itself."""
    assert load_settings(tmp_path)["backlog_view"] == "folders"
    assert save_settings(tmp_path, {"backlog_view": "order"})["backlog_view"] == "order"
    with pytest.raises(ValueError, match="backlog_view"):
        save_settings(tmp_path, {"backlog_view": "upside down"})
    (tmp_path / "settings.json").write_text(json.dumps({"backlog_view": 3}), encoding="utf-8")
    assert load_settings(tmp_path)["backlog_view"] == "folders"
