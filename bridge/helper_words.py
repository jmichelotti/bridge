"""Did the operator ask for this model in their own words? (ON-039)

Pure text rules. When they are not sure, the answer is None and Bridge asks with a card. A miss costs a click, while a
wrong yes would start a model nobody asked for, so the two sides are not alike:

- a **yes** has to look like a request on both sides of the model's name: an asking word that opens its part of the
  sentence or follows a word like "please", "and" or "can you", right before the name, and after it something one asks of
  somebody ("to review this", "what it thinks", "for the research"), not "in the test fixture" or "fails with a 400";
- a **no** counts almost anywhere: a refusing or waiting word in a sentence about that model, about other models or
  helpers at all, or in the same message after the request.

They were tried on the sentences in ``tests/test_helper_words.py``, with the real model names, among them several hundred
that others wrote, some of them to break the rule.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

# What people call a harness. Bridge's own names first.
HARNESS_WORDS: dict[str, tuple[str, ...]] = {
    "vibe": ("vibe", "mistral"),
    "opencode": ("opencode", "open code"),
    "codex": ("codex",),
    "claude": ("claude",),
    "agy": ("agy", "antigravity"),
}


@dataclass(frozen=True)
class Wanted:
    """The model a chat wants to ask. ``others`` are the labels of all other models Bridge knows. ``work``: it wants to hand work over,
    and a yes to questions is none for that."""

    harness_names: tuple[str, ...]
    model_label: str
    web: bool = False
    others: tuple[str, ...] = ()
    work: bool = False


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


_REACH = 600  # characters before a name that are looked at
_LONGEST = 4000  # characters of a sentence. What is longer was pasted, not said
_PLACES = 20  # of a name in one sentence, the last ones

# ---- words before the name ----

_ASKING = _set("ask use have let get tell give send hand run consult try want need like pass forward ping route delegate query pose put ship check see hear")
_DIRECT = _set("ask use have let get tell consult")  # right before a harness's name, when no model is named
_HANDING = _set("give send hand pass forward route delegate pose put ship")  # these hand something over *to* a model
_WISHING = _set("want need like")
_LEADS = _set("please and then also now just so next first finally again still go ok okay yes yeah sure instead afterwards meanwhile let's lets simply both")
_JOINING = _set("and then so")
_SUBJECTS = _set("the a an this that these those my our your its their his her it they we i he she you there all every each some most any which who no")
_REFUSING = _set("not no never without stop avoid except neither nor cannot dont cant wont didnt doesnt shouldnt isnt")
_REFUSING_PAIRS = {("instead", "of"), ("rather", "than"), ("no", "longer")}
# Words that may stand between a refusal and the name: "I don't want you to ask GLM", "stop using anything through Vibe".
_BETWEEN = _ASKING | _set("using asking letting having having involve involving call calling sending running trying anything need you me us to the any of ever even please either")
_FILLER = _set("a the my and or also both plus as well with at on in through via using by effort thinking level low medium high max maximum default minimal nor")
_OPINION = "opinions?|review|feedback|answer|advice|take|view|thoughts|input|verdict|look|read"
_ASKED_OF = re.compile(rf"(?:me |us )?(?:a |an |another |some |one more |the |its |your )?(?:[a-z\-]+ ){{0,3}}?(?:{_OPINION})(?: (?:on|about|of|for|regarding) .{{1,90}})? (?:from|of)$")
_ANY_MODEL = re.compile(rf"(?:me |us )?(?:a|an|any|some|another|one|one more) (?:[a-z\-]+ ){{0,2}}(?:model|helper|llm|ai|{_OPINION})(?: (?:on|about|of|for) .{{1,90}})? (?:through|via|from)$")
_GIVEABLE = re.compile(
    r"\b(?:this|it|that|these|them|everything|question|task|diff|files?|plan|spec|brief|code|logs?|errors?|trace|design|docs?|draft|review|research|job|work|rest|function|module|report|summary|"
    r"problem|bug|changelog|schema|query|proposal|idea|message|snippet|patch|changes?|sketch|script|text|page|list of \w+|implementation|tests?|config|output|results?|benchmark\w*|notes|readme|repo|commit|"
    r"rollout|migration|refactor\w*|summary|endpoint|class|component|regex|workflow|whole thing)\b"
)

# ---- words after the name ----

_WORK = (
    r"(?:look|review|check|research|answer|write|compare|find|search|think|explain|summari[sz]e|verify|investigate|analy[sz]e|design|plan|draft|comment|judge|assess|evaluate|audit|examine|study|"
    r"critique|challenge|brainstorm|sketch|weigh|propose|suggest|estimate|debug|describe|inspect|confirm|double-check|cross-check|recommend|dig|figure|help|handle|poke|see (?:if|whether|what)|"
    r"read (?!only\b)|do (?:it|this|that|these|the|all|some|a|your|my|more|most|one|another)\b|take (?:a|another|one|over)\b|go (?:over|through)\b|"
    r"give (?:me|us|its|his|feedback|an?)\b|tell (?:me|us)\b|have (?:a|another) (?:look|go|crack|shot|stab|try)\b|try (?:it|this|that|to)\b|test (?:it|this|that)\b|work (?:on|out)\b|say (?:what|whether|if|which)\b)"
)
_NOUN_OF_WORK = r"(?:review|research|work|question|task|job|analysis|opinion|implementation|coding|writing|search|comparison|summary|investigation|rest|bulk|brainstorming|critique|audit|look)"
_NEXT = r"and (?:then )?(?:tell|show|give|let|report|compare|summari[sz]e|come|bring|get|paste|wait|post|see|say|ask|have|continue|go on)\b"  # what Claude does with the answer
_END = r"(?:$|[.!?:;—–(]|- )"
_COMMA = (
    r",\s*(?:but|please|because|since|as|so|which|not|with|for|about|what|whether|if|how|why|to|independently|separately|too|also|again|now|first|using|focus|only|low|medium|high|max|"
    rf"and it|ask (?:it|if|whether|what|why|how|each|them)|{_NEXT}|and then|then (?:tell|show|give|report|continue|fix|go|compare|summari[sz]e))\b"
)
_ASKED = re.compile(
    rf"(?:{_END}|{_COMMA}|{_NEXT}|(?:to|what|whether|if|why|how|which|who|whom|where|when|about|for|again|once more|one more time|now|too|also|first|please|instead|here|the same|that|this|it|on|as well|"
    r"at the same time|in parallel|before|after|while|directly|separately|independently|next|right|quickly|briefly|a|an|for|with (?:this|the|a|my) (?:question|note|request))\b(?! (?:card|step|row|test|case)\b))"
)
_USED = re.compile(
    rf"(?:{_END}|{_COMMA}|{_NEXT}|(?:now|please|here|again|too|also|instead)\b(?! of)|for (?:this|it|that|them|everything|all of (?:it|this|that)|(?:the |my |this |that |a |our )?(?:[a-z\-]+ ){{0,3}}?{_NOUN_OF_WORK})\b|"
    rf"to {_WORK}|in this (?:session|chat|conversation|turn)\b|on (?:this|it|that)\b)"
)
_LET = re.compile(rf"(?:please |also |now |just |quickly )?{_WORK}")
_GOT = re.compile(rf"(?:'s? (?:own |honest |quick )?(?:{_OPINION}|help)\b(?! (?:card|to be|shown|in|into|under|from)\b)|to {_WORK})")
_TOLD = re.compile(rf"(?:to {_WORK}|what|about|that|why|how)\b")
_HANDED = re.compile(rf"(?:{_END}|{_COMMA}|{_NEXT}|for (?:a |an |its |their |some )?(?:[a-z\-]+ ){{0,2}}(?:{_OPINION}|comments|critique|analysis|check|teardown|summary)\b|with (?:the|this|a|my) (?:question|note|request)\b|now\b|first\b|please\b|to {_WORK}|whether|if|before)")
_GIVEN = re.compile(r"(?:the|this|these|that|my|our|a|all|it|both) (?:[\w\-]+ ){1,6}?and (?:ask|see|tell|have|get|let)\b|the (?:task|job) of\b")  # "send GLM the diff and ask whether"
_CHECKED = re.compile(rf"(?:{_END}|{_COMMA}|whether|if|about|on|that|first|before|again)")
_SEEN = re.compile(r"(?:thinks?|says|would (?:do|say|suggest|change)|makes of|has to say|comes up with|recommends|suggests|finds)\b")
_WISHED = re.compile(
    rf"(?:'s? (?:own |honest )?(?:{_OPINION})\s*(?:$|[.,;!—–]|(?:on|about|of|before|first|too|again|as well|and)\b)|to (?:please |also |quickly )?(?:read (?:the|this|it|through|my|our|all)|review|look at|check|research|"
    r"answer|weigh in|compare|find out|search|explain|summari[sz]e|verify|investigate|analy[sz]e|comment|judge|assess|evaluate|audit|critique|do (?:it|this|that|the|all)|write (?:the|a|this|up)|draft|design|think|help|tell (?:me|us)|give (?:me|us)|"
    r"take (?:a|another) (?:look|pass)|go (?:over|through))\b)"
)

# ---- work instead of a question: only what gives the model something to do counts ----

_LOOKING = r"(?:re-?search|review|search|analysis|comparison|audit|investigation|check|critique|brainstorming|planning|design|opinion|summary|report|look|thinking|feedback|reading|digging)"
_TOLD_TEXT = r"(?:list|overview|suggestions?|proposals?|recommendations?|comparison|summary|report|analysis|plan)"  # an answer, for which no file has to change
_DOES = (
    r"(?:implement|fix|build|code|refactor|change|add|finish|complete|port|migrate|convert|rename|update|remove|replace|extract|move|split|clean|optimi[sz]e|improve|correct|repair|develop|program|edit|apply|"
    r"adapt|extend|rewrite|redo|simplify|translate|wire|set up|carry out|take (?:care of|over|on)|work on|handle|tackle|"
    rf"(?:make|create)(?! (?:[a-z\-]+ ){{0,3}}?{_TOLD_TEXT}(?: (?:of|for|on|about)\b|\W*$))|"
    rf"(?:do|write)(?! (?:down|nothing|the same)\b)(?! (?:(?!and\b)[a-z\-]+ ){{0,3}}?(?:{_LOOKING}|{_TOLD_TEXT} (?:of|for|on|about))\b))\b"
)
_NOUN_OF_DOING = r"(?:cod(?:e|ing)|implementation|work|job|rest|bulk|fix(?:es)?|refactor(?:ing)?|migration|feature|tests?|tasks?|steps?|programming|changes?|cleanup|clean-up|port)"
# What may follow "for this" and "for the coding". Another noun makes it something else: "for the code review", "for the job name".
_SAID_ALL = (
    r"(?=\W*$|\s*[.!?:;—–(),]|\s+-|\s+(?:in|of|on|and|but|or|from|through|via|with|at|by|to|as|until|unless|instead|please|now|here|there|too|also|only|today|again|first|so|since|because|while|then|that|which|where|"
    r"when|whenever|if|you|we|i|it|left|needed|below|above|itself|low|medium|high|max)\b)"
)
_USED_TO_DO = re.compile(
    rf"(?:for (?:(?:this|that) one|this|it|that|them|everything|all of (?:it|this|that)|(?:this|the) (?:chat|session|conversation)|"
    rf"(?:the |my |this |that |all |a |our )?(?:(?!{_LOOKING}\b)[a-z\-]+ ){{0,3}}?{_NOUN_OF_DOING}(?: (?:parts?|side|bits?|phase|stuff|half|pieces?))?){_SAID_ALL}"
    rf"|as (?:the|your|my|our|a) (?:[a-z]+ )?(?:worker|coder|implementer|programmer)\b|(?:(?:here|now|please) )?to {_DOES})"
)
_LET_DO = re.compile(rf"(?:please |also |now |just |quickly |then )?{_DOES}")
_TOLD_TO_DO = re.compile(rf"to (?:please |also |quickly )?{_DOES}")
_HANDED_OVER = re.compile(rf"(?:{_END}|,\s*(?:please|now|low|medium|high|max|but|because|since|so|then|you)\b|now\b|first\b|please\b|to {_DOES})")
_GIVEN_TO_DO = re.compile(r"(?:this|it|that|these|them|everything|(?:this|that) one|(?:the |this |that |my |all |a )?(?:[a-z\-]+ ){0,3}?(?:cod(?:e|ing)|implementation|work|job|rest|fix(?:es)?|refactoring|migration|feature|tasks?|steps?|programming|cleanup))(?: over| off)? to")
_WANTS_WORDS = re.compile(r"\b(?:and|then) (?:ask|see|summari[sz]e|tell me|bring|compare|report|show)\b")  # "hand it to GLM and ask what it thinks"
_GIVEN_TASK = re.compile(
    rf"(?:the|this|that|a) (?:task|job) of (?!(?:[a-z\-]+ ){{0,3}}?(?:{_LOOKING}|finding|reviewing|checking|searching|looking|analy[sz]ing|comparing|researching|investigating|auditing|summari[sz]ing|explaining)\b)"
)
_ONLY_LOOKS = re.compile(
    r"\bread[- ]only\b|\b(?:only|just)(?: to| should)? (?:look|read)\b|\bnothing but\b|\b(?:change|edit|touch|write|modify) nothing\b"
    r"|\b(?:don't|do not|without) (?:chang|edit|touch|writ|modify)(?:e|ing)?(?: anything| any (?:files?|code)| files| code)\b(?! (?:in|outside|else|but|except|under|other|there)\b)"
)
# The words before "use DeepSeek for this" are spoken to Claude: "First:", but not "Title:", "TODO:" or "The docs say:".
_ADDRESSING = _LEADS | _set("step task claude note important reminder hi hey hello one two three more thing second third")
_WRITTEN = re.compile(r"\s*(?:#|\||(?:[-*+]\s*)?\[[ x]?\]|[\w.]+\s*=(?!=))")  # a heading, a table, a list of things to do, a program
_YOURSELF = re.compile(r"\byou do (?:(?:it|this|that)(?: one)? )?yourself\b|\bdo (?:it|this|that)(?: one)? yourself\b")

# ---- whole sentences ----

_MODAL = re.compile(r"\b(should|could|would) (we|i|it|you)\b|\b(i|we|it|you) (should|could|would|might)\b")  # before the name; after it, it is what the model is asked
_DOUBT = re.compile(r"\bfor (example|instance)\b|\be\.g\.|\bwhat if\b|\bsuch as\b|\bmaybe\b")
# Somebody describes a request instead of making it.
_ABOUT_WORDS = re.compile(
    r"\btest plan\b|\breproduce\b|\brepro\b|\bsteps to\b|\b(?:sentence|phrase|wording)\b|^(?:type|write|enter)\b|\b(?:in|for|during|from|with) (?:the|a|an|this|that|each|every) (?:[a-z0-9]+ ){0,2}"
    r"(?:tests?|fixture|spec|mockup|docs|example|screenshot|demo|readme)\b"
)
_WAIT = re.compile(
    r"\b(after|once|until|unless|when|as soon as|before) (?:i|we) (?:have |say|approve|confirm|agree|give|tell|ask|push|look|saw|see|decide|come|had|am|are|'ve|do|did)|\bif i (?:say|ask|tell|want|approve|agree|confirm)\b"
    r"|\bi (?:approve|confirm|agree|say so)\b|\bapproved? by me\b|\b(?:ask|check with) me\b|\bmy (?:ok|okay|approval|permission|go)\b|\b(?:show|send|give|tell) me\b.*\bfirst\b|\bfirst (?:show|send|give|tell) me\b"
    r"|(?<!not )\blater\b|\b(?:tomorrow|eventually|some ?day|one day|not (?:yet|now|today)|next (?:week|month|time)|at some point|in the future)\b"
)
_WHEN_I = re.compile(r"\b(?:when|once|until|unless|after) i\b")  # in the request itself: "ask GLM once I say so"
_POLITE = re.compile(r"(can|could|will|would) you\b")
_QUESTION = re.compile(
    r"(why|who|which|where|how|whether|did|does|do (you|we|they|i)|is|are|was|were|has|had|have (you|we|they)|have a look|what (do|does|did|is|are|was|were|would|if|happens))\b"
)
_UNSURE = _set("use try have let run want need like")
_WEB = re.compile(r"\b(research\w*|search\w*|look\w* up|web|online|internet)\b")
_INTRO = re.compile(r"for (?:(?:the|this|my|our|that|all|every) )?(?:[a-z']+ ){1,3}|(?:in|during) (?:this|the) (?:[a-z]+ )?(?:session|chat|conversation|turn) ")
_INTRO_REST = re.compile(r"(?:for|during) the rest of (?:this|the|our) (?:session|chat|conversation|day|task|plan)|from (?:now|here) on")
_FOR = re.compile(r"\bfor (?:(?:the|this|my|our|that) )?[a-z]+(?= and\b|,)")  # "use A for the research and B for the review"

# ---- taking it back ----

_NO = r"(?:not|no|never|without|stop|stopped|avoid|except|neither|nor|cannot|nothing|nobody|none|skip|leave|drop|forget|enough|quit|rather|only|away|\w+n't|dont|cant|wont)"
_NO_WORD = re.compile(rf"\b{_NO}\b|\boff limits\b|\bconfidential\b|\bkeep\b.*\bfrom\b")
_REPORT_VERB = re.compile(r"\s*(?:'s (?:report|answer|review|opinion)\s+)?(?:said|says|found|finds|thinks|thought|wrote|reported|reports|suggested|suggests|noticed|noted|missed|pointed|was right|is right|answered|agrees|agreed)\b")
_AGAIN = re.compile(r"\b(?:again|any ?more|any longer|no longer|from now on)\b")
_ANYBODY = re.compile(rf"\b{_NO}\b.*\b(?:other|another|any|different|outside|external|more|cheaper) (?:ai |language )?(?:models?|helpers?|llms?|harness(?:es)?)\b|\b{_NO}(?: \w+){{0,2}} helpers?\b|\b{_NO}\b.*\b(?:anyone|anybody) else\b|\bstop asking other\b")
_ASK_IT = re.compile(rf"\b{_NO}(?: \w+){{0,2}} (?:ask|asking|consult|consulting|bother|bothering)\b(?! (?:me|us|questions?|for)\b)")
_ASK_ME = re.compile(
    r"\b(?:ask|check with) me (?:first|before|each time|every time)\b|\b(?:ask|check with) me(?=[.,;!]|$)|\b(?:wait|waiting) for my (?:ok|okay|approval|permission|go)\b|\bget my (?:ok|okay|approval|permission)\b|\bneeds? my (?:ok|okay|approval|permission)\b"
)
# In the same message as the request, after it. "No, wait." takes it back, "No new dependencies." belongs to it.
_NAY = r"no(?=\W*$|\s*[^\w\s]|\s+(?:wait|don't|do|not|need|more|longer|thanks?|hold|stop|never|leave|cancel|forget|let|i|it|that|this|just|actually|sorry|way|chance|other|one|helpers?|models?)\b)"
_CHANGED_MY_MIND = r"on second thoughts?|never ?mind|scratch that|nah|nope|better not|(?:i |i've |i have )?changed my mind"
_AT_ONCE = re.compile(rf"(?:[,;—–]|\s-)\s*(?:(?:oh|hmm|but|well),? )*(?:no,? wait|actually,? no|{_CHANGED_MY_MIND})\b")  # in the same sentence
_ON_SECOND_THOUGHT = re.compile(
    rf"^(?:but |though |well,? |hmm,? |actually,? |oh,? |no,? |nah,? |sorry,? )*(?:{_NAY}|not yet|not now|later\b|wait\b(?! for (?:its|the|his|their) (?:answer|report|reply|result|response|opinion))|hold on|hold off|cancel|stop\b"
    rf"|(?:{_CHANGED_MY_MIND})\b|forget (?:it|that|this)(?=\W*$|\s*[,;.])|you do (?:it|this|that)(?: one)?(?: yourself| instead)?\W*$)"
    r"|\bnot yet\b|\b(?:do|you do) (?:it|this|that|the rest) yourself\b|^(?:only|but only)\b.*\b(?:i|my|me)\b|\b(?:show|send|give|tell) me\b.*\bfirst\b"
    r"|\b(?:don't|do not) (?:ask|start|send|call|use|run|consult|bother) (?:it|them|him|that|this|anyone|anybody|yet|now)\b|\b(?:don't|do not)[.!]?$"
)

# ---- names ----

_VARIANTS = _set("flash coder mini nano plus turbo pro air lite large small fast free")  # "DeepSeek V4.1 Pro" is not "Flash"
_GENERIC = _VARIANTS | _set("code preview latest medium instruct thinking high chat max big default recommended")
# Ordinary words that are a model's whole name too. "Use step 5 of the plan" asks for no model called Step 5.
_ORDINARY = _set("step beam muse ember contributor command nova falcon ring north trinity solar mercury dream titan sky granite marlin coral pickle sol terra luna astra argon sun moon star")
_ROUTE_NAMES = r"(?:vibe|mistral|opencode|open code|codex|claude code|claude|agy|antigravity)"
_ROUTE = re.compile(rf"\b(?:through|via|using|on|in)\s+(?:the\s+|my\s+|mistral\s+)?({_ROUTE_NAMES})\b(?!\s+(?:app|debug|acp|serve|cli)\b|[.\-]\w|'s)")
_VERSION = r"\d+(?:[.\-]\d+)*"
_GAP = rf"[\s\-_]*(?:(?:v\s*|[a-z](?=\d))?({_VERSION}))?"  # after a name: " V4.1", "-5.3", " K3.1", "3.7"
_EFFORT = re.compile(
    r"\s*\(?(?:(?:with|at|on)\s+(?:a\s+|an\s+)?(?:(?:low|medium|high|max|maximum|minimal|default)(?:\s+(?:effort|thinking|reasoning))?|(?:effort|thinking)\s+(?:low|medium|high|max|default))"
    r"|(?:low|medium|high|max|default)(?:\s+(?:effort|thinking))?|(?:effort|thinking)\s+(?:low|medium|high|max|default)|(?:mistral\s+)?hosted)\b\)?"
)


def _bare(label: str) -> str:
    """A label without its provider and its remarks: "OpenCode Go/GLM-5.3", "GLM-5.3 (Mistral Hosted)" -> "glm-5.3"."""
    return re.sub(r"\([^)]*\)", " ", label.rsplit("/", 1)[-1]).lower()


@lru_cache(maxsize=512)
def _names_in(label: str) -> tuple[str, ...]:
    """The words that name a model: "DeepSeek V4.1 Flash" -> ("deepseek",). "Mistral Medium 3.5" has only its harness's name, so all of them."""
    words = re.findall(r"[a-z]{3,}", _bare(label))
    names = [w for w in words if w not in _GENERIC and not any(w in known for known in HARNESS_WORDS.values())]
    return tuple(names or (words if len(words) > 1 else []))


@lru_cache(maxsize=512)
def _pattern(label: str) -> re.Pattern[str] | None:
    """How a model is named in a sentence. None when its name is an ordinary word, or has no word at all."""
    names = _names_in(label)
    if not names or (len(names) == 1 and names[0] in _ORDINARY):
        return None
    return re.compile(r"\b" + r"[\s\-_]*".join(rf"{re.escape(n)}(?![a-z]){_GAP}" for n in names))


def _version(found: re.Match[str]) -> str | None:
    return next((g.replace("-", ".") for g in found.groups() if g), None)


@lru_cache(maxsize=512)
def _variant(label: str) -> tuple[str | None, frozenset[str]]:
    """The version and the kind in a label: "DeepSeek V4.1 Flash 1214" -> ("4.1", {"flash"})."""
    pattern, low = _pattern(label), _bare(label)
    found = pattern.search(low) if pattern else None
    return _version(found) if found else None, _VARIANTS & frozenset(re.findall(r"[a-z]+", low))


def _known_names(wanted: Wanted) -> set[str]:
    return {n for label in wanted.others for n in _names_in(label) if n not in _ORDINARY and n not in _GENERIC and not any(n in known for known in HARNESS_WORDS.values())}


# ---- a message ----


def _own_text(message: str) -> str:
    """The message without quoted lines, code blocks, inline code and quotations. The quoted lines go first: a code block
    that ends in one of them does not end the quotation."""
    text = re.sub(r"(?m)^[^\S\n]*>.*$", "", message)
    text = re.sub(r"```.*?(```|\Z)", "\n", text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", " ", text)
    text = re.sub(r"[\"“][^\"“”\n]{0,400}[\"”]|‘[^‘’\n]{0,400}’", " ", text).replace("’", "'")
    return re.sub(r"(?<![\w'])'(?=\w)[^'\n]{2,300}(?<=\w)'(?!\w)", " ", text)


# A sentence ends before a capital, since "e.g. the parser" is one. Some words that take something back begin one in lower case too.
_ENDS = re.compile(r"(?<=[.!?])\s+(?=[^a-z]|(?:no|not|wait|stop|actually|never|don't|do not|hold|cancel|forget|scratch|later|but|nah|nope|hmm|on second|better not|you do)\b)|\n+")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _ENDS.split(text) if s.strip()]


def _names_another_route(low: str, at: int, wanted: Wanted, known: set[str]) -> bool:
    """"ask GLM 5.3 through Vibe" says nothing about GLM 5.3 on opencode. The first route after the model counts. One before it counts too, unless it belongs to a model named before that."""
    routes = [(m.start(), m[1]) for m in _ROUTE.finditer(low)]
    named = next((name for pos, name in routes if pos > at), None)
    if named is None:
        named = next((name for pos, name in reversed(routes) if pos < at and known.isdisjoint(re.findall(r"[a-z]+", low[:pos]))), None)
    return named is not None and not named.startswith(wanted.harness_names)


def _places(low: str, wanted: Wanted, known: set[str]) -> list[tuple[int, int]]:
    """Where the sentence names the wanted model, and not another version, kind or route of it: from where to where."""
    pattern = _pattern(wanted.model_label)
    if pattern is None:
        return []
    version, own_kinds = _variant(wanted.model_label)
    names, places = _names_in(wanted.model_label), []
    for found in list(pattern.finditer(low))[-_PLACES:]:
        said, kinds, end = _version(found), set(), found.end()
        while more := re.compile(r"[\s\-_]*(?:([a-z]+)\b|\d{3,4}\b)").match(low, end):
            if more[1] is not None and more[1] not in _VARIANTS:
                break
            kinds |= {more[1]} - {None}
            end = more.end()
        if (said and version and said != version) or not kinds <= own_kinds:
            continue
        if (said, kinds) != (version, own_kinds) and any(_names_in(o) == names and _variant(o) == (said, kinds) for o in wanted.others):
            continue  # "GLM 5.3" is a model of its own beside "GLM 5.3 Fast"
        if not _names_another_route(low, found.start(), wanted, known):
            places.append((found.start(), end))
    return places


def _harness_places(low: str, wanted: Wanted, known: set[str]) -> list[tuple[int, int]]:
    """Where the harness is named, in a sentence that names no model. Not "vibe-app-server", "codex.py", "Vibe's list", "opencode 1.19.5" or "Mistral Medium"."""
    if not known.isdisjoint(re.findall(r"[a-z]+", low)):
        return []
    named = "|".join(re.escape(h) for h in wanted.harness_names)
    found = re.finditer(rf"(?<![\w/\\.~\-])(?:{named})(?![\w/\\]|'s (?!(?:{_OPINION})\b)|[.\-]\w|\s+(?:v?\d|medium|large|small|cod(?:ing|er|ed)|app|debug|acp|serve|cli)\b)", low)
    return [(m.start(), m.end()) for m in found][-_PLACES:]


def _refuses(word: str) -> bool:
    return word in _REFUSING or word.endswith("n't")


def _asks(part: list[str], i: int) -> bool:
    """Whether the asking word at ``i`` is a request, and not a report ("my scripts use") or the operator's own plan ("let me ask")."""
    word = part[i]
    if word == "let" and part[i + 1 : i + 2] in (["me"], ["us"]):
        return False
    if word in ("see", "hear") and part[max(0, i - 2) : i] == ["let", "me"]:
        return True
    j = i - 1
    while j >= 0 and part[j] in _LEADS:
        j -= 1
    if j < 0:
        return True
    before, earlier = part[j], part[:j]
    if word in _WISHING:
        return before in ("i'd", "we'd") if word == "like" else before in ("i", "we")
    if before == "to" and j == i - 1 and earlier:
        if earlier[-1] in ("sure", "remember"):
            return True
        wish = earlier[:-1] if earlier[-1] in ("you", "claude") else earlier
        return bool(wish) and wish[-1] in ("like", "want", "need") and not {"i", "we", "i'd", "we'd"}.isdisjoint(wish)
    if before == "you":
        return bool(earlier) and earlier[-1] in ("can", "could", "will", "would", "please")
    if not _JOINING.isdisjoint(part[j + 1 : i]):  # "fix the parser and ask GLM", but not "the tests pass and use GLM"
        return part[0] not in _SUBJECTS and not _refuses(part[0]) and not (word in ("use", "run", "try") and part[0].endswith("s"))
    intro = part[:i]
    if _INTRO_REST.fullmatch(" ".join(intro)):
        return True
    return bool(_INTRO.fullmatch(" ".join(intro) + " ")) and _SUBJECTS.isdisjoint(intro[2:])


def _after(low: str, end: int, known: set[str], own: tuple[str, ...]) -> str:
    """What comes after the name, without the rest of a list of models, their routes and efforts."""
    names = "|".join(sorted((re.escape(n) for n in {*known, *own}), key=len, reverse=True))
    more = re.compile(
        rf"\s*(?:,\s*)?(?:(?:and also|and then|and|or|plus|as well as|also|then)\s+)?(?:the\s+)?(?:{names})(?![a-z])(?:[\s\-_]*(?:v\s*|[a-z](?=\d))?{_VERSION})?(?:[\s\-_]+(?:{'|'.join(_VARIANTS)}|\d{{3,4}})\b)*"
        if names
        else r"(?!)"
    )
    while end < len(low):
        found = more.match(low, end) or _EFFORT.match(low, end)
        if found is None:
            found = re.compile(r"\s*,?").match(low, end)
            route = _ROUTE.match(low, found.end()) if found else None
            space = re.compile(r"\s*,?\s*").match(low, end)
            route = _ROUTE.match(low, space.end()) if space else None
            if route is None:
                break
            end = route.end()
            continue
        if found.end() == end:
            break
        end = found.end()
    return low[end : end + 260].lstrip()


def _gives_work(word: str, part: list[str], near: bool, after: str) -> bool:
    """The same as `_goes_on` for work: it has to be something to do, not something to say."""
    if _ONLY_LOOKS.search(after) or _YOURSELF.search(after):
        return False
    if word in ("give", "hand", "delegate"):
        if part[-1:] == ["to"]:
            return _GIVEN_TO_DO.fullmatch(" ".join(part)) is not None and _HANDED_OVER.match(after) is not None and _WANTS_WORDS.search(after) is None
        return near and _GIVEN_TASK.match(after) is not None
    if not near:
        return False
    if word in ("have", "let"):
        return _LET_DO.match(after) is not None
    if word in ("use", "try"):
        return _USED_TO_DO.match(after) is not None
    return word in ("ask", "tell", "get", "want", "need", "like") and _TOLD_TO_DO.match(after) is not None


def _goes_on(word: str, part: list[str], near: bool, after: str, work: bool = False) -> bool:
    """Whether what stands between the asking word and the name, and what follows the name, is what one says to somebody."""
    if work:
        return _gives_work(word, part, near, after)
    between = " ".join(part)
    last = part[-1] if part else ""
    if word in _HANDING:
        if last == "to" or (word in ("route", "put") and last in ("through", "past")):
            return _GIVEABLE.search(between) is not None and _HANDED.match(after) is not None
        return word in ("give", "send", "hand") and near and _GIVEN.match(after) is not None
    if word == "run":
        return last in ("past", "by", "through") and _GIVEABLE.search(between) is not None and _HANDED.match(after) is not None
    if word == "check":
        return between == "with" and _CHECKED.match(after) is not None
    if word in ("see", "hear"):
        return between == "what" and _SEEN.match(after) is not None
    if word in ("ask", "get") and last in ("from", "of"):
        return _ASKED_OF.fullmatch(between) is not None and (_ASKED.match(after) is not None or _HANDED.match(after) is not None)
    if not near:
        return False
    if word in _WISHING:
        return _WISHED.match(after) is not None
    if word in ("have", "let"):
        return _LET.match(after) is not None
    if word == "get":
        return _GOT.match(after) is not None
    if word == "tell":
        return _TOLD.match(after) is not None
    if word in ("use", "try"):
        return _USED.match(after) is not None
    return _ASKED.match(after) is not None  # ask, consult, ping, query


def _judge_place(low: str, at: int, end: int, by_model: bool, wanted: Wanted, known: set[str]) -> bool | None:
    """What the sentence says about the model named at ``at``: a request, a refusal, or neither."""
    harness_words = {w for names in HARNESS_WORDS.values() for name in names for w in name.split()}
    skip = _FILLER | _GENERIC | known | harness_words | {f"{w}'s" for w in harness_words}
    cut = max(0, at - _REACH)
    tokens = re.findall(r"[a-z'\-]+|[,;:()—]", _FOR.sub(" ", low[cut:at] + "\0"))
    tokens = [t for t in tokens if t.strip("'")]

    def _word(token: str) -> bool:
        return re.match(r"[a-z']", token) is not None

    def _skipped(token: str) -> bool:
        return token in skip or token == "," or len(token) == 1 and token.isalpha()

    k = len(tokens) - 1  # back over a list: "ask A through X with low, B and"
    while k >= 0 and _skipped(tokens[k]):
        k -= 1
    listed = by_model and k >= 0 and tokens[k] in _ASKING
    stop = k if listed else len(tokens)
    edge = next((n for n in range(stop - 1, -1, -1) if not _word(tokens[n]) or tokens[n] == "but"), -1)
    part = [t for t in tokens[edge + 1 :] if _word(t)]

    for i, word in enumerate(part if by_model else []):  # for a harness see `_takes_back`
        width = 2 if tuple(part[i : i + 2]) in _REFUSING_PAIRS else 1 if _refuses(word) else 0
        if width and all(w in _BETWEEN or _skipped(w) for w in part[i + width :]):
            return False
    introduced = [t for t in tokens[:edge] if _word(t)] if edge >= 0 and tokens[edge] == ":" else []
    if len(introduced) > 3 or wanted.work and not _ADDRESSING.issuperset(introduced):
        return None  # "the last message was: ask GLM"

    after = _after(low, end, known, _names_in(wanted.model_label) if by_model else ())
    others = known | harness_words
    found = []
    for i, word in enumerate(part):
        if word not in _ASKING:
            continue
        between = part[i + 1 :]
        near = all(_skipped(w) for w in between)
        if by_model:
            if not listed and not others.isdisjoint(between):
                continue  # "ask Codex about GLM 5.3" asks another one
            if _goes_on(word, between, near, after, wanted.work):
                found.append(i)
        elif not between:
            if (word == "use" if wanted.work else word in _DIRECT) and _goes_on(word, between, True, after, wanted.work):  # "get Mistral to fix it" may mean the company
                found.append(i)
        elif not wanted.work and word in ("ask", "get") and _ANY_MODEL.fullmatch(" ".join(between)) and (_ASKED.match(after) or _HANDED.match(after)):
            found.append(i)
    found = [i for i in found if _asks(part, i)]
    if not found or _MODAL.search(low[cut:at]) and not _POLITE.match(low):
        return None
    if _AT_ONCE.search(low, end):
        return False
    if low.endswith("?") and not _POLITE.match(low):  # "Use GLM for this?" asks Claude, "Ask GLM: is this safe?" asks GLM
        return True if any(part[i] not in _UNSURE or "past" in part for i in found) else None
    return True


def _judge(sentence: str, wanted: Wanted, known: set[str]) -> bool | None:
    low = sentence.lower()
    if wanted.work and _WRITTEN.match(low):
        return None
    places = _places(low, wanted, known)
    by_model = bool(places)
    if not by_model:
        pattern = _pattern(wanted.model_label)
        if pattern is not None and pattern.search(low):
            return None  # it means another version, kind or route
        places = _harness_places(low, wanted, known)
    verdicts = [_judge_place(low, at, end, by_model, wanted, known) for at, end in places]
    if False in verdicts:
        return False
    if True not in verdicts:
        return None

    if _WAIT.search(low) or _WHEN_I.search(low):
        return False
    if _DOUBT.search(low) and not _POLITE.match(low):
        return None
    if _ABOUT_WORDS.search(low[: places[-1][0]]) or re.search(r"\btest plan\b|\breproduce\b", low):
        return None
    if _QUESTION.match(low) and not _POLITE.match(low):
        return None
    return True if not wanted.web or _WEB.search(low) else None


def _takes_back(sentence: str, wanted: Wanted) -> bool:
    """Whether a sentence that asks for nothing takes an earlier yes back, or wants to be asked first. When in doubt it does: that costs a click."""
    low = sentence.lower()
    if _ASK_ME.search(low) or _ANYBODY.search(low) or _ASK_IT.search(low):
        return True
    names = [n for n in _names_in(wanted.model_label) if n not in _GENERIC]
    if names and (found := re.search(rf"\b{re.escape(names[0])}(?![a-z]){_GAP}", low)):
        before, after = low[: found.start()], low[found.end() :]
        if _NO_WORD.search(before) or _WAIT.search(low):
            return True
        if _NO_WORD.search(after) and (_AGAIN.search(low) or not _REPORT_VERB.match(after)) and re.match(r"\s*(?:is|are|was|must|may|can|cannot|should|out|away|has|does|needs?|included|off|no|not|never|from|again)\b|\s*,", after):
            return True
    for name in wanted.harness_names:
        # Not "do not touch the Vibe adapter": nothing but the harness is meant.
        found = re.search(rf"\b{_NO}(?: [\w']+){{0,4}} {re.escape(name)}(?=\s*(?:$|[.,;!?]|any ?more|again|for|out|here|now|either|please|until|unless|yet|from now on|touch|do|look|review|see|read)\b|\s*$|[.,;!])", low)
        if found and " the " not in found[0]:
            return True
    return False


def asked_for(newest_first: Iterable[str], wanted: Wanted) -> tuple[bool | None, str]:
    """What the operator last said about asking this model, and in which sentence.

    True: asked for it. False: refused it, or wants to be asked first. None: said nothing that settles it.
    """
    known = _known_names(wanted)
    for message in newest_first:
        sentences = _sentences(_own_text(message))
        for n in range(len(sentences) - 1, -1, -1):
            if len(sentences[n]) > _LONGEST:
                continue
            verdict = _judge(sentences[n], wanted, known)
            if verdict is None:
                if _takes_back(sentences[n], wanted):
                    return False, sentences[n]
                continue
            if verdict is False:
                return False, sentences[n]
            if n and sentences[n - 1].endswith(":") and len(sentences[n - 1].split()) > 3:
                break  # "This is what I will write tomorrow:" and then the request
            for later in sentences[n + 1 :]:
                later_on = later[:_LONGEST].lower()
                if wanted.work:  # "Use DeepSeek for the tests. You do the rest yourself."
                    later_on = re.sub(r"\bdo the rest yourself\b", "", later_on)
                    if _ONLY_LOOKS.search(later_on):
                        return None, ""
                if _ON_SECOND_THOUGHT.search(later_on):
                    return False, later
            for earlier in sentences[:n]:
                if _ASK_ME.search(earlier[:_LONGEST].lower()) or re.match(r"(?:later\b|do not start yet\b|don't start yet\b)", earlier.lower()):
                    return False, earlier
            return True, sentences[n]
    return None, ""
