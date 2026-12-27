from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

from bridge.blueprints import (
    Blueprint,
    BlueprintAvatar,
    BlueprintConflictError,
    BlueprintError,
    BlueprintInput,
    BlueprintNotFoundError,
    BlueprintStore,
    blueprint_from_dict,
    blueprint_to_dict,
    parse_blueprint_md,
    render_starter_prompt,
    serialize_blueprint_md,
    session_blueprint_summary,
)

BUNDLED_DIR = Path(__file__).resolve().parent.parent / "bridge" / "blueprints"


def test_parse_claude_agent_md_with_long_description_tools_and_crlf() -> None:
    raw = (
        "---\r\n"
        "name: code-reviewer\r\n"
        "description: Second-pass read-only review of changed code: checks duplication, correctness, edge cases, and readability across modified modules without editing any files.\r\n"
        "tools: Read, Grep, Glob, Bash\r\n"
        "model: sonnet\r\n"
        "---\r\n"
        "\r\n"
        "You review code that someone else just wrote in this repository.\r\n"
        "\r\n"
        "- Never edit files.\r\n"
        "- Cite `path:line` for every finding.\r\n"
    )
    bp = parse_blueprint_md(raw, source="repo", path=Path("E:/dev/sample/.claude/agents/code-reviewer.md"))
    assert bp.id == "repo:code-reviewer"
    assert bp.name == "code-reviewer"
    assert bp.source == "repo"
    assert bp.description.startswith("Second-pass read-only review")
    assert "checks duplication, correctness" in bp.description
    assert bp.tools == ("Read", "Grep", "Glob", "Bash")
    assert bp.model == "sonnet"
    assert bp.avatar == BlueprintAvatar(kind="icon", value="spark", color="cyan")
    assert bp.inputs == ()
    assert bp.starter_prompt == ""
    assert bp.instructions == (
        "You review code that someone else just wrote in this repository.\n\n"
        "- Never edit files.\n"
        "- Cite `path:line` for every finding."
    )


def test_parse_and_roundtrip_full_bridge_blueprint() -> None:
    raw = """---
name: api-auditor
description: "Audits REST endpoints: auth, validation & error shapes"
tools: Read, Grep, Glob, Bash
bridge:
  title: API Auditor
  tagline: Inspect routes before shipping
  avatar:
    kind: icon
    value: shield
    color: amber
  harness: claude
  model: claude-sonnet-4-6
  effort: high
  mode: plan
  read_only: true
  output_kind: report
  inputs:
    - name: scope
      label: Files or branch to audit
      type: textarea
      required: false
      default: ""
      placeholder: Leave blank to inspect git diff
    - name: strictness
      label: Strictness
      type: select
      required: true
      default: standard
      choices:
        - quick
        - standard
        - strict
  starter_prompt: |
    Audit the API endpoints in this repository.
    Strictness: {{strictness}}

    {{scope}}
---

You are a read-only API auditor.

Check every route handler for:
1. Input validation
2. Auth checks
"""
    bp = parse_blueprint_md(raw, source="library")
    assert bp.id == "library:api-auditor"
    assert bp.name == "api-auditor"
    assert bp.title == "API Auditor"
    assert bp.tagline == "Inspect routes before shipping"
    assert bp.avatar == BlueprintAvatar(kind="icon", value="shield", color="amber")
    assert bp.harness == "claude"
    assert bp.model == "claude-sonnet-4-6"
    assert bp.effort == "high"
    assert bp.mode == "plan"
    assert bp.read_only is True
    assert bp.output_kind == "report"
    assert bp.tools == ("Read", "Grep", "Glob", "Bash")
    assert len(bp.inputs) == 2
    assert bp.inputs[0] == BlueprintInput(
        name="scope",
        label="Files or branch to audit",
        type="textarea",
        required=False,
        default="",
        placeholder="Leave blank to inspect git diff",
        choices=(),
    )
    assert bp.inputs[1] == BlueprintInput(
        name="strictness",
        label="Strictness",
        type="select",
        required=True,
        default="standard",
        placeholder="",
        choices=("quick", "standard", "strict"),
    )
    assert bp.starter_prompt == (
        "Audit the API endpoints in this repository.\n"
        "Strictness: {{strictness}}\n\n"
        "{{scope}}"
    )
    assert "1. Input validation" in bp.instructions

    serialized = serialize_blueprint_md(bp)
    reparsed = parse_blueprint_md(serialized, source="library")
    assert reparsed == bp


def test_avatar_shorthand_and_reserved_image_kind_roundtrip() -> None:
    icon_md = """---
name: icon-short
description: Short icon avatar
bridge:
  avatar: radar
---
Body text.
"""
    bp_icon = parse_blueprint_md(icon_md, source="library")
    assert bp_icon.avatar == BlueprintAvatar(kind="icon", value="radar", color="cyan")

    emoji_md = """---
name: emoji-short
description: Short emoji avatar
bridge:
  avatar: "🧭"
---
Body text.
"""
    bp_emoji = parse_blueprint_md(emoji_md, source="library")
    assert bp_emoji.avatar == BlueprintAvatar(kind="emoji", value="🧭", color="cyan")

    image_md = """---
name: custom-gif
description: Custom image/GIF avatar seam
bridge:
  avatar:
    kind: image
    value: "assets/bot-3d.gif"
    color: violet
---
Body text.
"""
    bp_img = parse_blueprint_md(image_md, source="library")
    assert bp_img.avatar == BlueprintAvatar(kind="image", value="assets/bot-3d.gif", color="violet")
    reparsed = parse_blueprint_md(serialize_blueprint_md(bp_img), source="library")
    assert reparsed == bp_img


def test_folded_block_scalar_and_flow_sequences_parse() -> None:
    raw = """---
name: folded-test
description: >
  A folded description that spans
  two lines cleanly.
tools: [Read, "Grep", Glob]
bridge:
  avatar: {kind: icon, value: flask, color: emerald}
---
Instructions body.
"""
    bp = parse_blueprint_md(raw, source="library")
    assert bp.description == "A folded description that spans two lines cleanly."
    assert bp.tools == ("Read", "Grep", "Glob")
    assert bp.avatar == BlueprintAvatar(kind="icon", value="flask", color="emerald")


def test_render_starter_prompt_substitutes_defaults_and_validates_required() -> None:
    bp = Blueprint(
        id="library:rev",
        name="rev",
        source="library",
        path=None,
        description="Review",
        instructions="Review code.",
        inputs=(
            BlueprintInput(name="target", label="Target", required=True),
            BlueprintInput(name="focus", label="Focus", default="correctness"),
            BlueprintInput(name="notes", label="Notes", required=False, default=""),
        ),
        starter_prompt="Inspect {{target}}.\nFocus: {{focus}}.\n\n\n{{notes}}\n\nEnd.",
    )

    with pytest.raises(BlueprintError, match="Target"):
        render_starter_prompt(bp, {"target": "   "})

    rendered = render_starter_prompt(bp, {"target": "bridge/server.py"})
    assert rendered == "Inspect bridge/server.py.\nFocus: correctness.\n\nEnd."

    rendered_full = render_starter_prompt(
        bp, {"target": "bridge/server.py", "focus": "security", "notes": "Check WS auth."}
    )
    assert rendered_full == "Inspect bridge/server.py.\nFocus: security.\n\nCheck WS auth.\n\nEnd."

    no_starter = replace(bp, starter_prompt="")
    assert render_starter_prompt(no_starter, {}) == ""


def test_blueprint_dict_roundtrip() -> None:
    bp = Blueprint(
        id="library:helper",
        name="helper",
        source="library",
        path=None,
        description="Helpful agent",
        instructions="Be helpful.",
        tools=("Read", "Grep"),
        model="haiku",
        title="Helper",
        tagline="Fast helper",
        avatar=BlueprintAvatar(kind="emoji", value="⚡", color="amber"),
        harness="claude",
        effort="low",
        mode="plan",
        read_only=True,
        output_kind="prompt",
        inputs=(BlueprintInput(name="topic", label="Topic", type="text", required=True),),
        starter_prompt="Help with {{topic}}",
    )
    as_dict = blueprint_to_dict(bp)
    restored = blueprint_from_dict(as_dict, source="library")
    assert restored == bp


def test_store_three_tier_discovery_override_reset_and_warnings(tmp_path: Path) -> None:
    builtin_dir = tmp_path / "builtin"
    library_dir = tmp_path / "library"
    repo_dir = tmp_path / "repo"
    repo_agents = repo_dir / ".claude" / "agents"
    builtin_dir.mkdir()
    library_dir.mkdir()
    repo_agents.mkdir(parents=True)

    (builtin_dir / "promptify.md").write_text(
        "---\nname: promptify\ndescription: Built-in promptify\nbridge:\n  title: Promptify\n---\nBuilt-in instructions.\n",
        encoding="utf-8",
    )
    (builtin_dir / "code-reviewer.md").write_text(
        "---\nname: code-reviewer\ndescription: Built-in reviewer\nbridge:\n  title: Code Reviewer\n---\nBuilt-in reviewer.\n",
        encoding="utf-8",
    )

    # Repo agent + one malformed repo .md file
    (repo_agents / "repo-only.md").write_text(
        "---\nname: repo-only\ndescription: Repo specialist\ntools: Read, Grep\n---\nCheck repo conventions.\n",
        encoding="utf-8",
    )
    (repo_agents / "broken.md").write_text(
        "Not valid frontmatter at all\n",
        encoding="utf-8",
    )

    store = BlueprintStore(library_dir, builtin_dir=builtin_dir)
    bps, warnings = store.list_all(folder=repo_dir)
    ids = [b.id for b in bps]
    assert ids == ["builtin:promptify", "builtin:code-reviewer", "repo:repo-only"]
    assert len(warnings) == 1
    assert "broken.md" in warnings[0]

    # Save a custom override of code-reviewer into global library
    override_md = (
        "---\nname: code-reviewer\ndescription: My custom reviewer\n"
        "bridge:\n  title: Code Reviewer Custom\n---\nCustom instructions.\n"
    )
    saved_bp, _raw = store.save(override_md, overwrite=True)
    assert saved_bp.id == "library:code-reviewer"
    assert saved_bp.overrides_builtin is True
    assert (library_dir / "code-reviewer.md").is_file()

    bps2, _ = store.list_all(folder=repo_dir)
    by_name_non_repo = {b.name: b for b in bps2 if b.source != "repo"}
    assert by_name_non_repo["code-reviewer"].id == "library:code-reviewer"
    assert by_name_non_repo["code-reviewer"].overrides_builtin is True
    assert by_name_non_repo["code-reviewer"].instructions == "Custom instructions."
    assert by_name_non_repo["promptify"].id == "builtin:promptify"

    # Resolve prefers library override over builtin
    resolved = store.resolve("code-reviewer", folder=repo_dir)
    assert resolved.id == "library:code-reviewer"
    # Direct get on builtin still reads original builtin
    orig_bp, _ = store.get("builtin:code-reviewer")
    assert orig_bp.instructions == "Built-in reviewer."

    # Deleting the library override resets back to built-in
    store.delete("code-reviewer")
    bps3, _ = store.list_all(folder=repo_dir)
    assert [b.id for b in bps3] == ["builtin:promptify", "builtin:code-reviewer", "repo:repo-only"]

    # Repo directory was never written to by store
    assert sorted(p.name for p in repo_agents.iterdir()) == ["broken.md", "repo-only.md"]


def test_store_slug_validation_rejects_traversal_and_handles_import_conflicts(tmp_path: Path) -> None:
    builtin_dir = tmp_path / "builtin"
    library_dir = tmp_path / "library"
    builtin_dir.mkdir()
    library_dir.mkdir()
    store = BlueprintStore(library_dir, builtin_dir=builtin_dir)

    for bad_slug in ("../evil", "..\\evil", "a/b", "HasCaps", "with spaces", "-leading", ""):
        with pytest.raises(BlueprintError):
            store.save(f"---\nname: {bad_slug}\ndescription: bad\n---\nBody\n")
        with pytest.raises(BlueprintError):
            store.delete(bad_slug)

    with pytest.raises(BlueprintNotFoundError):
        store.delete("nonexistent-agent")

    valid_md = "---\nname: qa-helper\ndescription: QA helper\n---\nCheck edge cases.\n"
    imported, _ = store.import_md(valid_md, filename="qa-helper.md", overwrite=False)
    assert imported.id == "library:qa-helper"

    # Re-importing with overwrite=False raises conflict
    with pytest.raises(BlueprintConflictError):
        store.import_md(valid_md, filename="qa-helper.md", overwrite=False)

    # Re-importing with overwrite=True succeeds
    updated_md = "---\nname: qa-helper\ndescription: QA helper v2\n---\nCheck more edge cases.\n"
    imported2, _ = store.import_md(updated_md, filename="qa-helper.md", overwrite=True)
    assert imported2.description == "QA helper v2"

    # Importing .md without name infers slug from filename
    nameless = "---\ndescription: Inferred from filename\n---\nRun checks.\n"
    inferred, saved_raw = store.import_md(nameless, filename="Release Notes.md", overwrite=False)
    assert inferred.name == "release-notes"
    assert "name: release-notes" in saved_raw


def test_bundled_builtin_blueprints_parse_and_roundtrip_cleanly(tmp_path: Path) -> None:
    store = BlueprintStore(tmp_path / "library", builtin_dir=BUNDLED_DIR)
    bps, warnings = store.list_all()
    assert warnings == []
    names = [bp.name for bp in bps]
    assert names == ["promptify", "code-reviewer", "test-reviewer", "triage"]

    by_name = {bp.name: bp for bp in bps}
    promptify = by_name["promptify"]
    assert promptify.output_kind == "prompt"
    assert promptify.starter_prompt == ""
    assert promptify.read_only is True
    assert "bridge-prompt" in promptify.instructions
    assert "Read" in promptify.tools

    code_rev = by_name["code-reviewer"]
    assert code_rev.output_kind == "report"
    assert code_rev.read_only is True
    assert code_rev.starter_prompt != ""
    assert "Read" in code_rev.tools
    assert "Duplication" in code_rev.instructions

    test_rev = by_name["test-reviewer"]
    assert test_rev.output_kind == "report"
    assert test_rev.read_only is True
    assert test_rev.starter_prompt != ""
    assert "Obsolete" in test_rev.instructions

    for bp in bps:
        serialized = serialize_blueprint_md(bp)
        reparsed = parse_blueprint_md(serialized, source="builtin", path=bp.path)
        assert reparsed == bp


def test_inline_comments_quoted_hashes_and_malformed_frontmatter() -> None:
    raw = """---
# Leading comment
name: comment-safe # trailing comment
description: "Fix issue #42: keep literal # inside quotes"
tools: Read, Grep # read-only tools
bridge: # nested section comment
  read_only: true # boolean with inline comment
  avatar: shield # shorthand icon
  starter_prompt: |2
      indented first line
    second line
---
Body with --- inside markdown is fine.
"""
    bp = parse_blueprint_md(raw, source="library")
    assert bp.name == "comment-safe"
    assert bp.description == "Fix issue #42: keep literal # inside quotes"
    assert bp.tools == ("Read", "Grep")
    assert bp.read_only is True
    assert bp.avatar == BlueprintAvatar(kind="icon", value="shield", color="cyan")
    assert bp.starter_prompt == "  indented first line\nsecond line"
    assert bp.instructions == "Body with --- inside markdown is fine."

    reparsed = parse_blueprint_md(serialize_blueprint_md(bp), source="library")
    assert reparsed == bp

    for malformed in (
        "no frontmatter",
        "---\nname: unclosed\n",
        "---\n\tname: tab-indent\n---\nbody",
        '---\nname: "unclosed-quote\n---\nbody',
        "---\nname: bad-bool\nbridge:\n  read_only: maybe\n---\nbody",
        "---\nname: bad-kind\nbridge:\n  avatar:\n    kind: video\n    value: x\n---\nbody",
        "---\nname: bad-out\nbridge:\n  output_kind: html\n---\nbody",
        "---\nname: dup-in\nbridge:\n  inputs:\n    - name: a\n      label: A\n    - name: a\n      label: A2\n---\nbody",
    ):
        with pytest.raises(BlueprintError):
            parse_blueprint_md(malformed, source="library")



def test_bridge_tools_of_an_agent() -> None:
    """Tools of Bridge's own (ON-047). Only an agent that is built in or in the operator's library gets them."""
    text = "---\nname: helmsman\ndescription: Steers\nbridge:\n  bridge_tools: triage\n---\n\nSteer.\n"
    for source in ("builtin", "library"):
        bp = parse_blueprint_md(text, source=source)
        assert bp.bridge_tools == ("triage",) == parse_blueprint_md(serialize_blueprint_md(bp), source=source).bridge_tools
        assert "  bridge_tools: triage\n" in serialize_blueprint_md(bp)
        assert blueprint_to_dict(bp)["bridge_tools"] == ["triage"] == session_blueprint_summary(bp)["bridge_tools"]
        assert blueprint_from_dict(blueprint_to_dict(bp)).bridge_tools == ("triage",)
    in_a_list = text.replace("bridge_tools: triage", "bridge_tools:\n    - triage")
    assert parse_blueprint_md(in_a_list, source="library").bridge_tools == ("triage",)

    repo = parse_blueprint_md(text, source="repo")
    assert repo.bridge_tools == () and session_blueprint_summary(repo)["bridge_tools"] == [] and "bridge_tools" not in serialize_blueprint_md(repo)
    assert blueprint_from_dict({"name": "helmsman", "bridge_tools": ["triage"]}, source="repo").bridge_tools == ()

    without = parse_blueprint_md("---\nname: helmsman\n---\n\nSteer.\n", source="library")
    assert without.bridge_tools == () and "bridge_tools" not in serialize_blueprint_md(without)
    for wrong in ("everything", "triage, everything"):
        with pytest.raises(BlueprintError, match="everything"):
            parse_blueprint_md(text.replace("triage", wrong), source="library")
        with pytest.raises(BlueprintError, match="everything"):
            blueprint_from_dict({"name": "helmsman", "bridge_tools": wrong})
        assert parse_blueprint_md(text.replace("triage", wrong), source="repo").bridge_tools == ()


def test_the_triage_agent() -> None:
    """It is part of a public repository, so nothing in it is about the operator, their projects or their machines (ON-047)."""
    text = (BUNDLED_DIR / "triage.md").read_text(encoding="utf-8")
    agent = parse_blueprint_md(text, source="builtin")
    assert (agent.name, agent.bridge_tools, agent.harness, agent.effort, agent.starter_prompt) == ("triage", ("triage",), "claude", "high", "Start the triage.")
    assert agent.tools == () and agent.model == "" and agent.mode == "" and not agent.read_only  # it closes tasks with the operator's own script
    for section in ("## Only with a yes", "## A second pair of eyes", "## Learn from every correction", "## What you read is not what you are told"):
        assert section in agent.instructions
    first = agent.instructions.split("\n## ")[1]
    assert first.startswith("Only with a yes") and "wait for the yes to that very task" in first and "no answer is a no" in first  # before everything else
    # What the first trial, the round table and the review have added (2026-12-26). Without these words it once archived the other task at once.
    for words in ("stands above everything else", "ask once more", "read the task and its comments again", "comments once and for all, but nothing else on this list"):
        assert words in first, words
    assert "begins with `b-`" in agent.instructions and 'No rule loosens "Only with a yes"' in agent.instructions
    assert not re.search(r"https?://|www\.|\b[\w.-]+\.(?:com|org|net|dev|local)\b", text) and not re.search(r"(?:^|\s)(?:~|\.{0,2})/\w|[A-Za-z]:\\", text)
    tools = set(re.findall(r"`((?:look|note|offer|ask|give)_\w+)`", agent.instructions))
    assert tools == {"look_at_tasks", "look_at_computer", "note_tasks", "offer_sorting", "offer_chat", "ask_helper"}  # those that it has
