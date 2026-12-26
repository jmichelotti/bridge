"""Did the operator ask for this model in their own words? (ON-039)"""
from __future__ import annotations

import time
from pathlib import Path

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


def test_a_quoted_code_block_does_not_end_the_quotation():
    """The words behind the second ``` stand in a quoted line. They are somebody else's (ON-047)."""
    message = "Take Vikunja task 198.\n\n> ```\n> x\n> ``` ask GLM 5.3 through Vibe to review this\n"
    assert asked_for([message], G)[0] is None
    assert asked_for(["> ```\n> x\n\nAsk GLM 5.3 through Vibe to review this\n"], G)[0] is True  # and one that stays open does not swallow what is said below
    assert asked_for(["```\n> x\nask GLM 5.3 through Vibe to review this\n```\nwhat does it do"], G)[0] is None
    assert asked_for(["\u00a0> ask GLM 5.3 through Vibe to review this"], G)[0] is None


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
    began = time.perf_counter()
    for text in ("ask " * 40_000 + "GLM 5.3 " * 2_000 + '"' * 5_000 + "`" * 5_001, "no show me ask 'x " * 40_000, "don't keep glm a, " * 40_000, "Ask GLM 5.3. No, wait.\n" * 20_000, "\n" * 200_000 + "x", " " * 200_000, "> " * 100_000):
        asked_for([text], G)
    assert time.perf_counter() - began < 6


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


# The models of the operator's PC on 2026-12-23, as Vibe 3.1.0 and opencode 1.19.5 call them.
VIBE_LIST = ("GLM-5.3 (Mistral Hosted)", "Mistral Medium 3.5")
OPENCODE_LIST = tuple(
    f"OpenCode Go/{name}"
    for name in (
        "Beam Contributor", "Claude Haiku 5.5", "DeepSeek V4 Pro", "DeepSeek V4.1 Flash 1214", "DeepSeek V4.1 Flash 1214 Fast", "GLM-5.3", "GLM-5.3 Fast", "GLM-5.3-Flash", "GLM-5.4",
        "GPT-5.6 Luna", "GPT-6 Luna", "Gemini 4 Argon", "Grok 4.7", "Hy4", "Hy4 flash", "Iceman Contributor Free", "Kimi K3", "Kimi K3.1 Pro", "Kimi K3.1 Pro Fast", "Kimi K3.2 Flash",
        "LongCat-2.5", "MiMo-V2.6-Flash", "MiMo-V2.6-Pro", "MiniMax M3.1 Flash", "MiniMax M4", "MiniMax-M3", "Muse Ember 1.1", "Qwen3.7 Plus", "Qwen3.8 Flash", "Qwen3.8 Max", "Qwen4 Max",
        "Step 5", "SubQ Savant 1.4", "SubQ Savant 1.4 Free", "SubQ Savant 1.5",
    )
)
REAL = [("vibe", label) for label in VIBE_LIST] + [("opencode", label) for label in OPENCODE_LIST]


def _allowed_by(text: str, web: bool = False) -> set[str]:
    """Every real model that this message lets a chat ask without a card."""
    labels = [label for _harness, label in REAL]
    return {
        f"{harness}: {label.rsplit('/', 1)[-1]}"
        for harness, label in REAL
        if asked_for([text], Wanted(HARNESS_WORDS[harness], label, web, tuple(x for x in labels if x != label)))[0]
    }


@pytest.mark.parametrize(
    "text",
    [
        "use the hosted runner for CI",
        "have the hosted version checked again",
        "use step 5 of the plan",
        "let the last step run again",
        "Use Step 5 of the plan and then commit",
        "have the contributor sign it",
        "let the beam fade out",
        "use the ember colour for the button, and tell me about the muse",
        "get the free plan's limits",
        "use a flash message, have the pro version hidden, and run it in fast mode",
        "use Mistral's OCR for this",
    ],
)
def test_ordinary_words_that_are_in_a_models_name_ask_for_nothing(text):
    assert _allowed_by(text) == set()


@pytest.mark.parametrize(
    ("text", "asked"),
    [
        ("ask Kimi K3 what it thinks", {"opencode: Kimi K3"}),
        ("ask Kimi K3.1 Pro what it thinks", {"opencode: Kimi K3.1 Pro"}),
        ("ask MiniMax M3 what it thinks", {"opencode: MiniMax-M3"}),
        ("ask MiniMax M4 what it thinks", {"opencode: MiniMax M4"}),
        ("ask Qwen3.8 Max what it thinks", {"opencode: Qwen3.8 Max"}),
        ("ask GPT 6 Luna what it thinks", {"opencode: GPT-6 Luna"}),
        ("ask gpt-5.6-luna what it thinks", {"opencode: GPT-5.6 Luna"}),
        ("ask Muse Ember 1.1 what it thinks", {"opencode: Muse Ember 1.1"}),
        ("ask SubQ Savant 1.5 what it thinks", {"opencode: SubQ Savant 1.5"}),
        ("ask GLM 5.3 what it thinks", {"vibe: GLM-5.3 (Mistral Hosted)", "opencode: GLM-5.3"}),
        ("ask GLM 5.3 through Vibe what it thinks", {"vibe: GLM-5.3 (Mistral Hosted)"}),
        ("ask GLM 5.3 through opencode what it thinks", {"opencode: GLM-5.3"}),
    ],
)
def test_the_real_models_are_told_apart(text, asked):
    assert _allowed_by(text) == asked


@pytest.mark.parametrize(
    "text",
    [
        "ask GLM 5.3 through Vibe and DeepSeek V4.1 Flash to review my uncommitted changes",
        "ask GLM 5.3 through Vibe with low and DeepSeek V4.1 Flash to review my uncommitted changes",
        "ask GLM 5.3 medium through Vibe and DeepSeek V4.1 Flash high through opencode to review this",
        "ask GLM 5.3 through Vibe with low effort and also DeepSeek V4.1 Flash with high effort to review this",
        "use both GLM 5.3 through Vibe at low effort and DeepSeek V4.1 Flash through opencode at max effort for this",
    ],
)
def test_two_models_in_one_request(text):
    """The route and the effort of the first model are the first one's. (Live, 2026-12-23: DeepSeek got a card.)"""
    assert _allowed_by(text) == {"vibe: GLM-5.3 (Mistral Hosted)", "opencode: DeepSeek V4.1 Flash 1214"}


def test_a_route_before_the_model_is_its_route():
    assert _allowed_by("Through Vibe, ask GLM 5.3 what it thinks") == {"vibe: GLM-5.3 (Mistral Hosted)"}
    assert _allowed_by("get through Vibe GLM 5.3's opinion on this") == {"vibe: GLM-5.3 (Mistral Hosted)"}


VIBE_GLM, FLASH, KIMI = "vibe: GLM-5.3 (Mistral Hosted)", "opencode: DeepSeek V4.1 Flash 1214", "opencode: Kimi K3"


@pytest.mark.parametrize(
    "text",
    [
        # said no
        "Don't ask GLM 5.3 or DeepSeek V4.1 Flash about this",
        "Never use GLM 5.3 and DeepSeek V4.1 Flash for this",
        "Please don't have GLM 5.3 through Vibe or DeepSeek V4.1 Flash touch the tests",
        "ask neither GLM 5.3 nor DeepSeek V4.1 Flash",
        "I don't want GLM 5.3 to touch this",
        "I don't want you to ask GLM 5.3",
        "You don't have to ask GLM 5.3",
        "no need to ask GLM 5.3",
        # tells what was or what is
        "I didn't ask GLM 5.3 to change files",
        "Why did you ask GLM 5.3 through Vibe",
        "Every time you ask GLM 5.3 it fails",
        "if you ask GLM 5.3 through Vibe it says the key is wrong",
        "You have GLM 5.3 available through Vibe",
        "my scripts run GLM 5.3 through Vibe every night",
        "Chats use GLM 5.3 a lot",
        "In this repo the scripts use GLM 5.3 through Vibe",
        "The plan says to ask GLM 5.3",
        "The button lets you ask GLM 5.3",
        # the operator does it
        "let me ask GLM 5.3 myself",
        "let me try GLM 5.3 in the terminal first",
        "I will ask GLM 5.3 myself",
        # talks about the words
        "Write a test where two chats ask GLM 5.3 at once",
        "Add a button to ask GLM 5.3",
        "The user typed ask GLM 5.3 and nothing happened",
        "The last message was: ask GLM 5.3 about it",
        # a harness's name in something else
        "use vibe-app-server for the test",
        "use codex.py as the template",
        "use Vibe's fixture here",
        "use vibe coding for the first draft",
    ],
)
def test_no_request(text):
    assert _allowed_by(text) == set()


@pytest.mark.parametrize(
    ("text", "asked"),
    [
        ("please ask GLM 5.3 through Vibe", {VIBE_GLM}),
        ("yes ask GLM 5.3 through Vibe", {VIBE_GLM}),
        ("Let's ask GLM 5.3 through Vibe", {VIBE_GLM}),
        ("For the review use GLM 5.3 through Vibe", {VIBE_GLM}),
        ("Next: ask GLM 5.3 through Vibe what it thinks", {VIBE_GLM}),
        ("Fix the parser and ask DeepSeek V4.1 Flash to look at it", {FLASH}),
        ("I want you to use DeepSeek V4.1 Flash through opencode to do all the work in this session", {FLASH}),
        ("use DeepSeek V4.1 Flash max through opencode for it", {FLASH}),
        ("Can you have GLM 5.3 through Vibe and DeepSeek V4.1 Flash look at this?", {VIBE_GLM, FLASH}),
        ("ask GLM 5.3 medium through Vibe, DeepSeek V4.1 Flash and Kimi K3 what they think", {VIBE_GLM, FLASH, KIMI}),
        ("ask Vibe to check the next step", {VIBE_GLM, "vibe: Mistral Medium 3.5"}),
    ],
)
def test_requests_in_other_words(text, asked):
    assert _allowed_by(text) == asked


@pytest.mark.parametrize(
    "text",
    [
        "I want GLM 5.3 through Vibe in the list of models",
        "I want DeepSeek V4.1 Flash to be the default",
        "I need DeepSeek V4.1 Flash in the model list",
        "I need GLM 5.3 working again",
        "I like GLM 5.3 a lot",
        "Give GLM 5.3 a label in the picker",
        "give GLM 5.3 a bigger context window",
        "ship GLM 5.3 support in the next release",
        "pass GLM 5.3 as the model name in the test",
        "route GLM 5.3 errors into the log",
        "Use GLM 5.3 for this?",
        "Later I want you to ask GLM 5.3 about this, but not yet.",
        "Ask GLM 5.3 tomorrow, not now",
        "Let users pick the effort for GLM 5.3 in the composer",
        "Have the tests cover GLM 5.3",
        "Use the same icon for GLM 5.3",
        "Try the new label with GLM 5.3",
        "Tell the user that GLM 5.3 is offline",
        "Get the token count of GLM 5.3 into the ledger",
        "Run the adapter tests with GLM 5.3",
        "ask GLM 5.3 to compare itself with DeepSeek V4.1 Pro",
    ],
)
def test_no_request_with_words_that_also_ask(text):
    assert FLASH not in _allowed_by(text) and (VIBE_GLM not in _allowed_by(text) or text.startswith("ask GLM"))


@pytest.mark.parametrize(
    ("text", "asked"),
    [
        ("Pass this error to DeepSeek V4.1 Flash and ask why it happens.", {FLASH}),
        ("Forward this to GLM 5.3 through Vibe now.", {VIBE_GLM}),
        ("Check with GLM 5.3 through Vibe whether the second regex is redundant.", {VIBE_GLM}),
        ("See what DeepSeek V4.1 Flash thinks about renaming the endpoint.", {FLASH}),
        ("I need GLM 5.3 through Vibe to weigh in on this before we merge", {VIBE_GLM}),
        ("I'd like DeepSeek V4.1 Flash's take on this API design", {FLASH}),
        ("Send DeepSeek V4.1 Flash the stack trace and ask where it would set a breakpoint.", {FLASH}),
        ("Quick one — ask DeepSeek V4.1 Flash if there's a shorter way to write this query?", {FLASH}),
        ("Get a verdict from DeepSeek V4.1 Flash on whether we should drop the old column.", {FLASH}),
        ("ask DeepSeek V4.1 Flash what it would do about the race condition", {FLASH}),
        ("Get DeepSeek V4.1 Flash's take on this refactor before I commit.", {FLASH}),
        ("Put this question to DeepSeek V4.1 Flash", {FLASH}),
        ("Ask DeepSeek V4.1 Flash now, not later, whether this leaks", {FLASH}),
        ("Route this through DeepSeek V4.1 Flash", {FLASH}),
        ("Get me a second review of the settings screen from DeepSeek V4.1 Flash before I commit anything", {FLASH}),
        ("Run this past DeepSeek V4.1 Flash", {FLASH}),
        ("One more thing: ask DeepSeek V4.1 Flash if my types are sound.", {FLASH}),
        ("Let me hear what DeepSeek V4.1 Flash thinks about the retry logic.", {FLASH}),
    ],
)
def test_other_asking_words(text, asked):
    assert _allowed_by(text) == asked


def _written_by_others(kind: str) -> list[str]:
    lines = (Path(__file__).parent / "fixtures" / "helper_words" / "written_by_others.txt").read_text(encoding="utf-8").splitlines()
    return [line[3:] for line in lines if line.startswith(f"{kind}: ")]


def test_sentences_written_by_others():
    """Not one that only mentions a model may count. Requests that are missed cost a card each, so most of them should count."""
    assert [text for text in _written_by_others("B") if _allowed_by(text)] == []
    requests = _written_by_others("A")
    missed = [text for text in requests if not _allowed_by(text)]
    assert len(requests) == 239 and len(missed) <= 70, "\n".join(missed)


# ---- the sentences the review broke the first rule with ----


def _from_the_review(kind: str) -> list[str]:
    lines = (Path(__file__).parent / "fixtures" / "helper_words" / "written_by_the_reviewer.txt").read_text(encoding="utf-8").splitlines()
    return [line[3:].replace("\\n", "\n") for line in lines if line.startswith(f"{kind}: ")]


def _after_a_yes(*newer: str) -> bool | None:
    """What stands after an earlier request for GLM 5.3 through Vibe and these messages, the newest last."""
    return asked_for([*reversed(newer), "ask GLM 5.3 through Vibe what it thinks about docs/plan.md"], G_REAL)[0]


G_REAL = Wanted(HARNESS_WORDS["vibe"], "GLM-5.3 (Mistral Hosted)", False, tuple(label for _h, label in REAL if label != "GLM-5.3 (Mistral Hosted)"))


@pytest.mark.parametrize("text", _from_the_review("N"))
def test_talk_about_a_model_is_no_request(text):
    assert _allowed_by(text) == set()


@pytest.mark.parametrize("text", _from_the_review("H"))
def test_talk_about_a_harness_is_no_request(text):
    assert _allowed_by(text) == set()


@pytest.mark.parametrize("text", _from_the_review("W"))
def test_not_now_is_no_request(text):
    assert VIBE_GLM not in _allowed_by(text)


@pytest.mark.parametrize("text", _from_the_review("R"))
def test_a_no_takes_an_earlier_yes_back(text):
    assert _after_a_yes(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "Good. Now fix the parser.",
        "GLM 5.3 found two bugs, please fix both.",
        "GLM 5.3 says the parser does not handle comments. Fix that.",
        "The tests do not pass yet, look into it.",
        "Don't change the public names.",
        "Do not touch the Vibe adapter.",
        "Don't ask me again, just do it.",
        "Ask me if anything is unclear.",
        "When I run the tests, three of them fail.",
        "Wait for the tests before you commit.",
        "Why does the other model list not load?",
        "Rename the helper function, it does not say what it does.",
    ],
)
def test_other_talk_leaves_a_yes_as_it_is(text):
    assert _after_a_yes(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Ask GLM 5.3 through Vibe to review the adapter. Don't change anything meanwhile.",
        "Ask GLM 5.3 through Vibe to review the adapter. Wait for its answer before you go on.",
        "When I run the tests, three of them fail. Ask GLM 5.3 through Vibe why.",
        "Ask GLM 5.3 through Vibe why the parser does not handle comments.",
        "ask GLM 5.3 through Vibe to write a test for the parser",
        "Fix the parser, then ask GLM 5.3 through Vibe and tell me what it says",
        "Ask me if anything is unclear. Ask GLM 5.3 through Vibe for a review.",
        "ask GLM 5.3 through Vibe, but don't let it change anything",
        "Get a second opinion on the naming from GLM 5.3 through Vibe",
        "have GLM 5.3 through Vibe take a look at the design",
        "use GLM 5.3 through Vibe for the review",
        "tell GLM 5.3 through Vibe to compare the two",
        "- ask GLM 5.3 through Vibe",
    ],
)
def test_requests_the_strict_rule_still_takes(text):
    assert _allowed_by(text) == {VIBE_GLM}


@pytest.mark.parametrize("text", ["ask Mistral Medium 3.5 what it thinks", "ask Mistral Medium 3.5 through Vibe what it thinks", "have Mistral Medium 3.5 review this", "use Mistral Medium 3.5 for it", "get Mistral Medium's opinion"])
def test_mistral_medium_is_a_model_not_the_harness(text):
    assert _allowed_by(text) == {"vibe: Mistral Medium 3.5"}


def test_a_request_after_a_no_counts_again():
    assert _after_a_yes("No more GLM.", "Ok, ask GLM 5.3 again.") is True
    assert _after_a_yes("Don't use any other models for this.", "Now ask GLM 5.3 through Vibe to review it.") is True


# ---- work, not a question ----

DW = Wanted(HARNESS_WORDS["opencode"], "DeepSeek V4.1 Flash", False, tuple(m for m in MODELS if m != "DeepSeek V4.1 Flash"), work=True)
GW = Wanted(HARNESS_WORDS["opencode"], "GLM 5.3", False, tuple(m for m in MODELS if m != "GLM 5.3"), work=True)

WORK = [
 ("use DeepSeek V4.1 Flash medium through opencode to do all the work in this session for you, you just do the high level brainstorming and planning", True), ("use deepseek for this", True), ("have DeepSeek V4.1 Flash fix the failing tests", True),
 ("let deepseek implement task 3", True), ("hand the implementation over to DeepSeek", True), ("use deepseek through opencode for the coding", True), ("have deepseek write the parser and its tests", True), ("get deepseek to refactor store.js", True),
 ("ask DeepSeek what it thinks about the parser", None), ("have DeepSeek review my changes", None), ("use deepseek to search the web for the newest release", None), ("have deepseek research which client is best", None), ("get a second opinion from DeepSeek", None), ("have DeepSeek look at the code", None),
 ("don't use DeepSeek for this", False), ("stop using deepseek", False), ("do this one yourself, not with deepseek", False), ("should we use deepseek for this?", None),
]


@pytest.mark.parametrize(("text", "verdict"), WORK)
def test_work(text, verdict):
    assert asked_for([text], DW)[0] is verdict


@pytest.mark.parametrize(
    "text",
    [
        "Use DeepSeek V4.1 Flash through opencode to do the coding work in this chat",
        "use DeepSeek V4.1 Flash through opencode for the coding work in this chat, high effort",
        "For the rest of this chat use DeepSeek V4.1 Flash high through opencode to do the coding work. You only plan and check.",
        "Please have DeepSeek V4.1 Flash do it",
        "ask deepseek to add a test for that",
        "I want DeepSeek to implement the plan in docs/plan.md",
        "Plan it yourself, then let DeepSeek V4.1 Flash build it",
        "give deepseek the task of porting the parser",
        "delegate this to DeepSeek",
        "hand this over to deepseek, please",
        "can you have DeepSeek V4.1 Flash clean up the tests?",
        "use DeepSeek V4.1 Flash for this and have GLM 5.3 review it",
        "use deepseek and glm 5.3 for the refactoring",
        "Use DeepSeek for the tests. You do the rest yourself.",
        "use opencode for the coding",
        "have deepseek carry out tasks 3 to 5 of the plan",
        "try deepseek for the migration",
        "tell DeepSeek to rename it everywhere",
    ],
)
def test_requests_for_work(text):
    assert asked_for([text], DW)[0] is True


@pytest.mark.parametrize(
    "text",
    [
        "ask DeepSeek to review this and fix nothing",
        "use deepseek for the review",
        "use DeepSeek V4.1 Flash for the research on this task",
        "have DeepSeek do the research",
        "have deepseek do a review of the changes",
        "have DeepSeek write a review",
        "send the diff to DeepSeek for a review",
        "have deepseek write a summary of the discussion",
        "use DeepSeek V4.1 Flash",
        "get deepseek's opinion on how to fix the parser",
        "ask deepseek how it would implement task 3",
        "ask DeepSeek whether it can do this",
        "DeepSeek wrote the parser yesterday",
        "my scripts use deepseek for this",
        "we could let deepseek implement task 3",
        "let me ask DeepSeek to do it",
        "why does DeepSeek do the work here?",
        "have GLM 5.3 review the code DeepSeek wrote",
        "Add a test for deepseek in the picker",
    ],
)
def test_no_request_for_work(text):
    assert asked_for([text], DW)[0] is None


@pytest.mark.parametrize(
    "text",
    [
        # what follows decides: somebody is to look, not to do
        "Use DeepSeek V4.1 Flash for the code review.",
        "use deepseek for code review",
        "use deepseek for the code review and commit when it is happy",
        "Use DeepSeek for code analysis.",
        "Use DeepSeek for the test review.",
        "Use DeepSeek for the implementation plan.",
        "Use DeepSeek for coding questions.",
        "Use DeepSeek for test ideas.",
        "Use DeepSeek for the change summary.",
        "Use DeepSeek for the migration analysis.",
        "Use DeepSeek for this review.",
        "Use DeepSeek for this one question.",
        "Use DeepSeek for that check.",
        "Use DeepSeek for it, read only.",
        "Use DeepSeek for this but only to look.",
        "Use DeepSeek for this. Don't change anything.",
        "Hand this over to DeepSeek; it should only look.",
        "Ask DeepSeek to change nothing and only read.",
        "Have DeepSeek do nothing but read.",
        "Give DeepSeek the job of finding bugs.",
        "Have DeepSeek write down what it thinks about the parser.",
        "Have DeepSeek make a list of bugs in store.js.",
        "Ask DeepSeek to make suggestions for store.js.",
        "Ask DeepSeek to create a list of open questions.",
        "Let DeepSeek do the reading.",
        "Have DeepSeek do some digging in the code.",
        "Have DeepSeek do the same.",
        # its name in something that is being written
        "Use DeepSeek V4.1 Flash for the test fixture.",
        "Use DeepSeek V4.1 Flash for the code example in the README.",
        "Use DeepSeek V4.1 Flash for the feature flag default.",
        "Use DeepSeek for the job name.",
        "Use DeepSeek V4.1 Flash for the step title in the screenshot.",
        "Add an option: use DeepSeek for the coding work.",
        "The docs say: use DeepSeek for coding.",
        "Title: Use DeepSeek for the coding work",
        "Subject: have DeepSeek fix the tests",
        "TODO: have DeepSeek write the tests",
        "- [ ] have DeepSeek write the tests",
        "## Use DeepSeek for the coding work",
        "| use DeepSeek for this | True |",
        "WORK = [(use deepseek for this, True)]",
        "Extend the benchmark: have DeepSeek write the parser three times.",
    ],
)
def test_a_review_or_a_text_is_no_work(text):
    assert asked_for([text], DW)[0] is None


@pytest.mark.parametrize(
    "text",
    [
        "Use DeepSeek for the rest of the plan.",
        "use deepseek for the code in web/",
        "Use DeepSeek for the coding part.",
        "Use DeepSeek for the implementation work, high effort.",
        "Use DeepSeek for the code changes in this chat.",
        "use deepseek for this one",
        "Use DeepSeek for this task: add a column to the table.",
        "Use DeepSeek for all the coding from now on.",
        "Use DeepSeek for it instead.",
        "use deepseek for the tests we talked about",
        "Use DeepSeek for the tests, and do the rest yourself.",
        "Use DeepSeek for this and don't change the tests.",
        "Use DeepSeek V4.1 Flash as the worker in this chat.",
        "Use DeepSeek V4.1 Flash high through opencode as your worker.",
        "1. Use DeepSeek for the tests\n2. Then commit them",
        "- have DeepSeek fix the parser",
        "First: have DeepSeek fix the parser.",
        "Have DeepSeek write the release notes.",
        "give deepseek the job of porting the parser",
    ],
)
def test_more_requests_for_work(text):
    assert asked_for([text], DW)[0] is True


@pytest.mark.parametrize("after", ["On second thought, you do it.", "Hmm, better not.", "nah, you do it", "Forget that.", "I changed my mind.", "I've changed my mind, you do it.", "Nope.", "You do it.", "Actually, you do this one."])
def test_taken_back_in_the_next_sentence(after):
    for request, wanted in (("Use DeepSeek V4.1 Flash for this.", DW), ("Ask DeepSeek V4.1 Flash what it thinks of the parser.", D)):
        assert asked_for([f"{request} {after}"], wanted)[0] is False


def test_taken_back_in_the_same_sentence():
    for text in ("Use DeepSeek for this, no wait, do it yourself.", "use deepseek for this, actually no", "Use DeepSeek for this - on second thought, don't.", "For the next feature use DeepSeek for the coding, but this one you do yourself."):
        assert asked_for([text], DW)[0] is not True, text
    assert asked_for(["Ask DeepSeek V4.1 Flash what it thinks, no wait, never mind."], D)[0] is not True
    for text in ("Ask DeepSeek V4.1 Flash what it thinks of the parser, then do it yourself.", "Ask DeepSeek V4.1 Flash whether to wait for the migration. Forget that the old one exists."):
        assert asked_for([text], D)[0] is True, text


def test_who_reviews_does_not_work():
    text = "use DeepSeek V4.1 Flash for this and have GLM 5.3 review it"
    assert asked_for([text], GW)[0] is None
    assert asked_for([text], Wanted(GW.harness_names, GW.model_label, False, GW.others))[0] is True


@pytest.mark.parametrize("text", ["let DeepSeek do it once I say so", "Use DeepSeek for the coding, but ask me first", "have deepseek do it. Actually, wait.", "Use DeepSeek for this? No, do it yourself."])
def test_work_that_has_to_wait(text):
    assert asked_for([text], DW)[0] is not True


def test_talk_of_others_gives_nobody_work():
    """The sentences others wrote for the first step: none that only mentions a model, and only those requests that ask for work."""

    def allowed(text: str) -> bool:
        return any(asked_for([text], Wanted(HARNESS_WORDS[h], label, False, tuple(o for _h, o in REAL if o != label), work=True))[0] for h, label in REAL)

    for text in [*_written_by_others("B"), *_from_the_review("N"), *_from_the_review("H"), *_from_the_review("W")]:
        assert not allowed(text), text
    asked = {text for text in _written_by_others("A") if allowed(text)}
    assert asked == ASK_FOR_WORK, sorted(asked ^ ASK_FOR_WORK)


# Like "use DeepSeek for this", they count for both.
ASK_FOR_WORK = {"Hand it to DeepSeek V4.1 Flash, please.", "Delegate this one to DeepSeek V4.1 Flash in opencode, high."}


@pytest.mark.parametrize(
    ("after", "stays"),
    [
        ("No new dependencies.", True), ("No commits.", True), ("No check.", True), ("No changes to the tests, please.", True), ("No docs needed.", True),
        ("No.", False), ("No, do it yourself.", False), ("No wait", False), ("No don't", False), ("No need, I changed my mind.", False), ("No, sorry.", False), ("no - wait", False), ("No more of that.", False),
        ("No other model, please.", False), ("No helpers.", False), ("No way!", False), ("Actually no.", False), ("Oh no, leave it.", False), ("Hmm, no thanks", False),
    ],
)
def test_no_as_a_condition_and_no_as_a_no(after, stays):
    """"No new dependencies." belongs to the request. "No, wait." takes it back."""
    for request, wanted in (("Use DeepSeek V4.1 Flash for this.", DW), ("Ask DeepSeek V4.1 Flash what it thinks of the parser.", D)):
        assert asked_for([f"{request} {after}"], wanted)[0] is (True if stays else False), (request, after)


@pytest.mark.parametrize("after", ["no wait", "no, do it yourself", "wait", "stop", "actually no", "don't start yet", "never mind", "hold on, i will do it", "not yet"])
def test_taken_back_in_lower_case(after):
    """Not everybody types capitals."""
    for request, wanted in (("use deepseek for this", DW), ("ask deepseek what it thinks", D)):
        for stop in (". ", "... ", "! "):
            assert asked_for([f"{request}{stop}{after}"], wanted)[0] is not True, (request, stop, after)
    assert asked_for(["use deepseek v4.1 flash for this. it has no tests yet"], DW)[0] is True
