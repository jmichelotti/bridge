"""Did the operator ask for this model in their own words? (ON-039)"""
from __future__ import annotations

import pytest

from bridge.helper_words import HARNESS_WORDS, Wanted, asked_for

MODELS = ("GLM 5.3", "Devstral 3", "DeepSeek V4.1 Flash", "GPT-6.3 Astra", "Mistral Medium 3.5", "Kimi K3", "Qwen3.7 Max", "Big Pickle")


def _wanted(harness: str, model: str, web: bool = False) -> Wanted:
    return Wanted(HARNESS_WORDS[harness], model, web, tuple(m for m in MODELS if m != model))


G, Gw, Go = _wanted("vibe", "GLM 5.3"), _wanted("vibe", "GLM 5.3", True), _wanted("opencode", "GLM 5.3")
V, C = _wanted("vibe", "Devstral 3"), _wanted("codex", "GPT-6.3 Astra")
D, Dw = _wanted("opencode", "DeepSeek V4.1 Flash"), _wanted("opencode", "DeepSeek V4.1 Flash", True)

CASES = [
 ("ask GLM 5.3 medium what it thinks about X through Vibe", G, True), ("ask GLM 5.3 medium what it thinks about X through Vibe", Gw, None),
 ("have GLM 5.3 do the research on this task through Vibe", G, True), ("have GLM 5.3 do the research on this task through Vibe", Gw, True),
 ("use DeepSeek V4.1 Flash medium through opencode to do all the work in this session for you, you just do the high level brainstorming and planning", D, True),
 ("Without changing anything, ask GLM 5.3 through Vibe to review this", G, True), ("When the tests pass, ask GLM 5.3 to look at the diff", G, True),
 ("Can you ask GLM 5.3 what it thinks?", G, True), ("I want GLM 5.3 to read the spec and tell me what is missing", G, True), ("I'd like to have GLM 5.3 look at this", G, True),
 ("Get a second opinion through Vibe", G, True), ("hand the implementation over to DeepSeek", D, True), ("ask deepseek and glm 5.3 for their opinion", G, True), ("use glm5.3 for it", G, True),
 ("ask Codex to review it", C, True), ("ask GLM 5.3, but don't let it change anything", G, True), ("use deepseek to search the web for the newest release", Dw, True),
 ("GLM 5.3 through Vibe is the broken combination. Investigate locally", G, None), ("What does GLM 5.3 think?", G, None), ("Should we use Codex for this?", C, None), ("You could ask GLM 5.3", G, None),
 ("fix the Vibe adapter", G, None), ("We use GLM 5.3 through Vibe here already", G, None), ("I want full Mistral Vibe parity with Claude Code", G, None), ("we should try to add codex to the statusline", C, None),
 ("Not sure if we can get cost from codex", C, None), ("Never edit anything in ~/.vibe", G, None), ("ask GLM 5.2 through Vibe", G, None), ("Use DeepSeek v4 for this", D, None),
 ("use DeepSeek V4.1 Pro for this", D, None), ("ask GLM 5.3 through Vibe to review this", Go, None), ("ask GLM 5.3 through Vibe to review this", V, None), ("get a second opinion through Vibe", V, True),
 ("ask GLM 5.3 through Vibe and DeepSeek V4.1 Flash through opencode", G, True), ("ask GLM 5.3 through Vibe and DeepSeek V4.1 Flash through opencode", D, True),
 ("ask GLM 5.3 through Vibe and DeepSeek V4.1 Flash through opencode", Go, None),
 ('He said "ask GLM 5.3 about it" yesterday', G, None), ("```\nask GLM 5.3\n```\nwhat does this script do", G, None), ("> ask GLM 5.3 about it\nI disagree with this", G, None),
 ("if I for example tell claude to have GLM 5.3 do the research on this task through Vibe then I would see it", G, None),
 ("Ask GLM 5.3 only after I approve the budget", G, False), ("Let GLM 5.3 look at it once I say so", G, False), ("Don't use Codex.", C, False), ("don\u2019t use Codex", C, False),
 ("Stop asking GLM", G, False), ("no longer use GLM for this", G, False), ("Use Sonnet instead of GLM 5.3", G, False), ("Please don't let Codex touch the tests", C, False), ("Ask GLM 5.3 about it. Actually no, don't ask GLM.", G, False),
]


@pytest.mark.parametrize(("text", "wanted", "verdict"), CASES)
def test_one_message(text, wanted, verdict):
    assert asked_for([text], wanted)[0] is verdict


def test_newest_wins():
    assert asked_for(["The GLM 5.3 answer looks good.", "Ask GLM 5.3 about it."], G)[0] is True
    assert asked_for(["Stop asking GLM.", "Ask GLM 5.3 about it."], G) == (False, "Stop asking GLM.")

def test_the_last_sentence_of_a_message_wins():
    assert asked_for(["Ask GLM 5.3 about it. On second thought, don't ask GLM."], G) == (False, "On second thought, don't ask GLM.")


def test_the_sentence_comes_back_as_it_was_written():
    text = "Fix the parser first.\nThen ask GLM 5.3 medium, through Vibe, what it thinks. Do not commit."
    assert asked_for([text], G) == (True, "Then ask GLM 5.3 medium, through Vibe, what it thinks.")


def test_nothing_said():
    assert asked_for([], G) == (None, "")
    assert asked_for(["Fix the parser.", ""], G) == (None, "")


def test_a_pasted_wall_of_text_is_quick():
    text = "ask " * 40_000 + "GLM 5.3 " * 2_000 + '"' * 5_000 + "`" * 5_001
    asked_for([text], G)


# As opencode 1.19.5 names them on the operator's PC.
GO = ("DeepSeek V4 Pro", "DeepSeek V4.1 Flash 1214", "DeepSeek V4.1 Flash 1214 Fast", "GLM-5.3", "GLM-5.3 Fast", "GLM-5.3-Flash", "GLM-5.4", "GPT-6 Luna")


@pytest.mark.parametrize(
    ("text", "asked"),
    [
        ("use DeepSeek V4.1 Flash for it", {"DeepSeek V4.1 Flash 1214"}),
        ("use deepseek-v4.1-flash through opencode", {"DeepSeek V4.1 Flash 1214"}),
        ("use DeepSeek V4.1 Flash Fast for it", {"DeepSeek V4.1 Flash 1214 Fast"}),
        ("ask GLM 5.3 medium what it thinks", {"GLM-5.3"}),
        ("ask GLM 5.3 Flash what it thinks", {"GLM-5.3-Flash"}),
        ("ask GLM 5.4 what it thinks", {"GLM-5.4"}),
        ("ask GLM what it thinks", {"GLM-5.3", "GLM-5.3 Fast", "GLM-5.3-Flash", "GLM-5.4"}),  # any of them will do
        ("ask GLM 5.2 what it thinks", set()),
        ("ask DeepSeek V4.1 Pro what it thinks", set()),
        ("ask GPT 6 Luna what it thinks", {"GPT-6 Luna"}),
    ],
)
def test_near_twins_are_told_apart(text, asked):
    labels = [f"OpenCode Go/{name}" for name in GO]
    got = {
        name for name, label in zip(GO, labels)
        if asked_for([text], Wanted(HARNESS_WORDS["opencode"], label, False, tuple(x for x in labels if x != label)))[0]
    }
    assert got == asked
