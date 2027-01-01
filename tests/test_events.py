import json
import os
from pathlib import Path

import pytest

from bridge.events import KINDS, Event, clean, to_record
from bridge.paths import data_dir, load_settings


def test_to_record_cleans_lone_surrogates():
    rec = to_record(Event("text", {"text": "a\ud83dz", "message_id": "m"}), 1, 0.0)
    json.dumps(rec).encode("utf-8")  # must not raise
    assert rec["data"]["text"] == "a\ufffdz"
    assert rec["seq"] == 1
    assert rec["ts"] == 0.0
    assert rec["kind"] == "text"
    assert rec["turn_id"] is None
    assert rec["parent_id"] is None


def test_to_record_cleans_nested_structures():
    rec = to_record(
        Event(
            "tool_updated",
            {"tool_id": "t", "nested": ["ok", {"bad\udc00key": "v\ud800"}]},
            turn_id="turn\ud800",
            parent_id="p\udfff",
        ),
        2,
        1.5,
    )
    json.dumps(rec).encode("utf-8")
    assert rec["data"]["nested"][1] == {"bad\ufffdkey": "v\ufffd"}
    assert rec["turn_id"] == "turn\ufffd"
    assert rec["parent_id"] == "p\ufffd"


def test_clean_preserves_valid_unicode():
    assert clean("hello 🚀 world") == "hello 🚀 world"
    assert clean("x\ud83dy") == "x\ufffdy"


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        to_record(Event("nope", {}), 1, 0.0)


def test_kinds_contains_all_spec_kinds():
    expected = {
        "user_message",
        "text",
        "thinking",
        "tool_started",
        "tool_updated",
        "request_opened",
        "request_closed",
        "queued",
        "unqueued",
        "turn_done",
        "usage",
        "context",
        "commands",
        "options",
        "title",
        "history_cleared",
        "state",
        "error",
        "helper_call",
        "helper_report",
        "helper_review",
        "helper_rule",
        "chat_offer",
        "chat_offer_state",
        "sorting_offer",
        "sorting_offer_state",
        "task_started",
        "task_ended",
    }
    assert KINDS == expected


def test_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "custom"))
    assert data_dir() == tmp_path / "custom"


def test_data_dir_is_the_systems_unless_it_is_overridden(monkeypatch, tmp_path):
    from bridge import system

    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "other"))
    assert data_dir() == tmp_path / "other"
    monkeypatch.delenv("BRIDGE_DATA_DIR")
    assert data_dir() == tmp_path / "usual"


@pytest.mark.skipif(os.name != "nt", reason="Windows: LOCALAPPDATA")
def test_data_dir_defaults_to_localappdata(monkeypatch, tmp_path):
    monkeypatch.delenv("BRIDGE_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert data_dir() == tmp_path / "Bridge"


def test_load_settings_missing_and_corrupt_return_defaults(tmp_path):
    defaults = load_settings(tmp_path)
    assert defaults == {
        "hidden_commands": {"claude": [], "agy": []},
        "default_harness": "claude",
        "saved_folders": [],
        "backlog_order": [],
        "backlog_view": "folders",
        "file_openers": {
            "default": "vscode",
            "by_extension": {
                ".txt": "notepad",
                ".py": "vscode",
                ".md": "vscode",
            },
        },
        "show_statusline": True,
        "monthly_spend_cap": None,
        "model_aliases": {},
        "deck_look": "",
        "new_chat_worker": None,
        "look_for_updates": False,
        "other_computer": "",
        "task_source": {"on": False, "kind": "vikunja", "place": "", "left_out": [], "first_line": "Take {source} task {key}."},
        "triage": {"harness": "", "folder": "", "model": "", "effort": "", "mode": ""},
    }
    (tmp_path / "settings.json").write_text("{not json", encoding="utf-8")
    assert load_settings(tmp_path) == defaults


def test_load_settings_merges_over_defaults(tmp_path):
    (tmp_path / "settings.json").write_text(
        json.dumps({"hidden_commands": {"claude": ["doctor"]}, "extra": 1}),
        encoding="utf-8",
    )
    loaded = load_settings(tmp_path)
    assert loaded["default_harness"] == "claude"
    assert loaded["hidden_commands"] == {"claude": ["doctor"], "agy": []}
    assert loaded["extra"] == 1
