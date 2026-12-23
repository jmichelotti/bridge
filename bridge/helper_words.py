"""Did the operator ask for this model in their own words? (ON-039)

Pure text rules. When they are not sure, the answer is None and Bridge asks with a card. So a miss costs a click, while a
wrong yes would start a model nobody asked for: what counts has to look like a request, an asking word that opens its part
of the sentence or follows a word like "please", "and" or "can you", shortly before the name. They were tried on the
sentences in ``tests/test_helper_words.py``, with the real model names, and on the operator's own notes.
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
    """The model a chat wants to ask. ``others`` are the labels of all other models Bridge knows."""

    harness_names: tuple[str, ...]
    model_label: str
    web: bool = False
    others: tuple[str, ...] = ()


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


_NEAR = 8  # words allowed between the asking word and the name
_REACH = 600  # characters before a name that are looked at
_PLACES = 20  # of a name in one sentence, the last ones
_ASKING = _set("ask use have let get tell give send hand run consult try want need like pass forward ping route delegate query pose put ship check see hear")
_HANDING = _set("give send hand pass forward route delegate pose put ship")  # these hand something over *to* a model: "ship GLM 5.3 support" does not
_WISHING = _set("want need like")
_DIRECT = _set("ask use have let get tell consult")  # right before a harness's name, when no model is named
_LEADS = _set("please and then also now just so next first finally again still go ok okay yes yeah sure instead afterwards meanwhile let's lets simply both")
_JOINING = _set("and then so")
_SUBJECTS = _set("the a an this that these those my our your its their his her it they we i he she you there all every each some most any which who no")
_REFUSING = _set("not no never without stop avoid except neither nor cannot dont cant wont didnt doesnt shouldnt isnt")
_REFUSING_PAIRS = {("instead", "of"), ("rather", "than"), ("no", "longer")}
# Words that may stand between a refusal and the name: "I don't want you to ask GLM", "stop using anything through Vibe".
_BETWEEN = _ASKING | _set("using asking letting having having involve involving call calling sending running trying anything need you me us to the any of ever even please either touch")
_FILLER = _set("a the my and or also both plus as well with at on in through via using by effort thinking level low medium high max maximum default minimal nor")
_MODAL = re.compile(r"\b(should|could|would) (we|i|it|you)\b|\b(i|we|it|you) (should|could|would|might)\b")  # before the name; after it, it is what the model is asked
_DOUBT = re.compile(r"\bfor (example|instance)\b|\be\.g\.|\bwhat if\b|\bsuch as\b|\bmaybe\b")
_UNSURE = _set("use try have let run want need like")
_WAIT = re.compile(
    r"\b(after|once|until|unless|when) i\b|\bi (approve|confirm|agree|say so)\b|\b(ask|check with) me\b|\bmy (ok|okay|approval|permission|go)\b"
    r"|(?<!not )\blater\b|\b(tomorrow|eventually|some ?day|one day|not (yet|now|today)|next (week|month|time)|at some point|in the future)\b"
)
# "I want GLM to read the spec", not "I want GLM to be the default" or "I want GLM in the list".
_WISHED = re.compile(
    r"(?:[^,;:.!?]|\.(?=\d)){0,60}?(?:'s (?:own )?(?:opinion|review|feedback|answer|advice|take|view|thoughts|input|verdict|research|help)|\bto (?:please |also |quickly )?(?:read|review|look|check|"
    r"research|answer|weigh|tell|give|do|write|compare|find|search|help|work|take|go|think|explain|summari[sz]e|verify|investigate|analy[sz]e|see|say|design|plan|draft|comment|judge|assess|evaluate|handle|have))\b"
)
_GIVEN = re.compile(  # "send GLM the diff"
    r"(?:[^,;:.!?]|\.(?=\d)){0,60}?\b(?:the|this|these|that|my|our|a|all) (?:\w+ )?(?:task|job|question|brief|work|plan|spec|diff|look|files?|code|stack trace|trace|errors?|logs?|design|doc|draft|problem|function|module|test|report|query|schema)\b"
)
_POLITE = re.compile(r"(can|could|will|would) you\b")
_QUESTION = re.compile(
    r"(why|who|which|where|how|whether|did|does|do (you|we|they|i)|is|are|was|were|has|had|have (you|we|they)|what (do|does|did|is|are|was|were|would|if|happens))\b"
)
_WEB = re.compile(r"\b(research\w*|search\w*|look\w* up|web|online|internet)\b")
_VARIANTS = _set("flash coder mini nano plus turbo pro air lite large small fast free")  # "DeepSeek V4.1 Pro" is not "Flash"
_GENERIC = _VARIANTS | _set("code preview latest medium instruct thinking high chat max big default recommended")
# Ordinary words that are a model's whole name too. "Use step 5 of the plan" asks for no model called Step 5.
_ORDINARY = _set("step beam muse ember contributor command nova falcon ring north trinity solar mercury dream titan sky granite marlin coral pickle sol terra luna astra argon sun moon star")
_ROUTE = re.compile(r"\b(?:through|via|using)\s+(?:the\s+|my\s+|mistral\s+)?([a-z]+(?:\s+code\b)?)")
_OPINION = _set("opinion opinions review feedback answer advice take view thoughts input verdict model helper")
_FOR = re.compile(r"\bfor (?:(?:the|this|my|our|that) )?[a-z]+(?= and\b|,)")  # "use A for the research and B for the review"
_INTRO = re.compile(r"for (?:(?:the|this|my|our|that|all|every) )?(?:[a-z']+ ){1,3}|(?:in|during) (?:this|the) (?:[a-z]+ )?(?:session|chat|conversation|turn) ")
_VERSION = r"\d+(?:[.\-]\d+)*"
_GAP = rf"[\s\-_]*(?:(?:v\s*|[a-z](?=\d))?({_VERSION}))?"  # after a name: " V4.1", "-5.3", " K3.1", "3.7"


def _bare(label: str) -> str:
    """A label without its provider and its remarks: "OpenCode Go/GLM-5.3", "GLM-5.3 (Mistral Hosted)" -> "glm-5.3"."""
    return re.sub(r"\([^)]*\)", " ", label.rsplit("/", 1)[-1]).lower()


@lru_cache(maxsize=512)
def _names_in(label: str) -> tuple[str, ...]:
    """The words that name a model: "DeepSeek V4.1 Flash" -> ("deepseek",)."""
    return tuple(w for w in re.findall(r"[a-z]{3,}", _bare(label)) if w not in _GENERIC and not any(w in known for known in HARNESS_WORDS.values()))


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
    return {n for label in wanted.others for n in _names_in(label) if n not in _ORDINARY}


def _own_text(message: str) -> str:
    """The message without code blocks, inline code, quoted lines and quotations."""
    text = re.sub(r"```.*?(```|\Z)", "\n", message, flags=re.S)
    text = re.sub(r"(?m)^\s*>.*$", "", re.sub(r"`[^`\n]*`", " ", text))
    return re.sub(r"[\"“][^\"“”\n]{0,400}[\"”]", " ", text).replace("’", "'")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[^a-z])|\n+", text) if s.strip()]


def _names_another_route(low: str, at: int, wanted: Wanted, known: set[str]) -> bool:
    """"ask GLM 5.3 through Vibe" says nothing about GLM 5.3 on opencode. The first route after the model counts. One before it counts too, unless it belongs to a model named before that."""
    routes = [(m.start(), m[1]) for m in _ROUTE.finditer(low) if any(m[1].startswith(names) for names in HARNESS_WORDS.values())]
    named = next((name for pos, name in routes if pos > at), None)
    if named is None:
        named = next((name for pos, name in reversed(routes) if pos < at and known.isdisjoint(re.findall(r"[a-z]+", low[:pos]))), None)
    return named is not None and not named.startswith(wanted.harness_names)


def _places(low: str, wanted: Wanted, known: set[str]) -> list[int]:
    """Where the sentence names the wanted model, and not another version, kind or route of it."""
    pattern = _pattern(wanted.model_label)
    if pattern is None:
        return []
    version, own_kinds = _variant(wanted.model_label)
    names, places = _names_in(wanted.model_label), []
    for found in list(pattern.finditer(low))[-_PLACES:]:
        said, kinds = _version(found), set()
        for word in re.findall(r"[a-z]+", low[found.end() : found.end() + 60]):
            if word not in _VARIANTS:
                break
            kinds.add(word)
        if (said and version and said != version) or not kinds <= own_kinds:
            continue
        if (said, kinds) != (version, own_kinds) and any(_names_in(o) == names and _variant(o) == (said, kinds) for o in wanted.others):
            continue  # "GLM 5.3" is a model of its own beside "GLM 5.3 Fast"
        if not _names_another_route(low, found.start(), wanted, known):
            places.append(found.start())
    return places


def _harness_places(low: str, wanted: Wanted, known: set[str]) -> list[int]:
    """Where the harness is named, in a sentence that names no other model. Not "vibe-app-server", "codex.py" or "Vibe's list"."""
    if not known.isdisjoint(re.findall(r"[a-z]+", low)):
        return []
    named = "|".join(re.escape(h) for h in wanted.harness_names)
    found = re.finditer(rf"(?<![\w/\\.~\-])(?:{named})(?![\w/\\]|'s|[.\-]\w| cod(?:ing|er|ed)\b)", low)
    return [m.start() for m in found][-_PLACES:]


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
    return bool(_INTRO.fullmatch(" ".join(intro) + " ")) and _SUBJECTS.isdisjoint(intro[2:])


def _refuses(word: str) -> bool:
    return word in _REFUSING or word.endswith("n't")


def _fits(part: list[str], i: int, after: str, near: bool) -> bool:
    """Whether the asking word at ``i`` goes with what stands before and after the model's name. ``near``: nothing of weight is between the two."""
    word, last = part[i], part[-1]
    if word in _WISHING:
        return _WISHED.match(after) is not None
    if word in _HANDING:
        return last == "to" or (word in ("route", "put") and last in ("through", "past")) or (word in ("give", "send", "hand") and i == len(part) - 1 and _GIVEN.match(after) is not None)
    if word == "check":
        return last == "with" and i == len(part) - 2
    if word in ("see", "hear"):
        return last == "what" and i == len(part) - 2
    if word == "run":
        return last in ("past", "by", "through")
    # "let GLM look at it" and "get a second opinion from GLM", but not "let users pick an effort for GLM"
    return near or (word in ("ask", "get") and last in ("from", "of") and not _OPINION.isdisjoint(part[i + 1 : -1]))


def _judge_place(low: str, at: int, by_model: bool, known: set[str]) -> bool | None:
    """What the sentence says about the model named at ``at``: a request, a refusal, or neither."""
    skip = _FILLER | _GENERIC | known | {w for names in HARNESS_WORDS.values() for name in names for w in name.split()}
    cut = max(0, at - _REACH)
    tokens = re.findall(r"[a-z']+|[,;:()—]|\s[-–]\s", _FOR.sub(" ", low[cut:at] + "\0"))

    def _skipped(token: str) -> bool:
        return token in skip or token == "," or len(token) == 1 and token.isalpha()

    k = len(tokens) - 1  # back over a list: "ask A through X with low, B and"
    while k >= 0 and _skipped(tokens[k]):
        k -= 1
    listed = by_model and k >= 0 and tokens[k] in _ASKING
    end = k if listed else len(tokens)
    edge = next((n for n in range(end - 1, -1, -1) if not re.match(r"[a-z']", tokens[n]) or tokens[n] == "but"), -1)
    part = [t for t in tokens[edge + 1 :] if re.match(r"[a-z']", t)]

    for i, word in enumerate(part):
        width = 2 if tuple(part[i : i + 2]) in _REFUSING_PAIRS else 1 if _refuses(word) else 0
        if width and all(w in _BETWEEN or _skipped(w) for w in part[i + width :]):
            return False
    if edge >= 0 and tokens[edge] == ":" and sum(bool(re.match(r"[a-z']", t)) for t in tokens[:edge]) > 3:
        return None  # "the last message was: ask GLM"

    if by_model:
        after = low[at : at + 200]
        between = [sum(not _skipped(x) for x in part[i + 1 :]) for i in range(len(part))]
        found = [i for i, w in enumerate(part) if w in _ASKING and between[i] <= _NEAR and _fits(part, i, after, between[i] == 0)]
        if not listed:  # "ask Codex about GLM 5.3" asks another one
            others = known | {w for names in HARNESS_WORDS.values() for name in names for w in name.split()}
            found = [i for i in found if others.isdisjoint(part[i + 1 :])]
    elif part and part[-1] in ("through", "via", "from"):
        found = [i for i, w in enumerate(part[:-1]) if w in _ASKING and len(part) - i - 2 <= _NEAR and not _OPINION.isdisjoint(part[i + 1 : -1])]
    else:
        found = [len(part) - 1] if part and part[-1] in _DIRECT else []
    found = [i for i in found if _asks(part, i)]
    if not found or _MODAL.search(low[cut:at]) and not _POLITE.match(low):
        return None
    if low.endswith("?") and not _POLITE.match(low):  # "Use GLM for this?" asks Claude, "Ask GLM: is this safe?" asks GLM
        return True if any(part[i] not in _UNSURE or "past" in part for i in found) else None
    return True


def _judge(sentence: str, wanted: Wanted, known: set[str]) -> bool | None:
    low = sentence.lower()
    by_model = bool(places := _places(low, wanted, known))
    if not by_model:
        pattern = _pattern(wanted.model_label)
        if pattern is not None and pattern.search(low):
            return None  # it means another version, kind or route
        places = _harness_places(low, wanted, known)
    verdicts = [_judge_place(low, at, by_model, known) for at in places]
    if False in verdicts:
        return False
    if True not in verdicts:
        return None

    if _WAIT.search(low):
        return False
    if _DOUBT.search(low) and not _POLITE.match(low):
        return None
    if _QUESTION.match(low) and not _POLITE.match(low):
        return None
    return True if not wanted.web or _WEB.search(low) else None


def asked_for(newest_first: Iterable[str], wanted: Wanted) -> tuple[bool | None, str]:
    """What the operator last said about asking this model, and in which sentence.

    True: asked for it. False: refused it, or wants to be asked first. None: said nothing that settles it.
    """
    known = _known_names(wanted)
    for message in newest_first:
        for sentence in reversed(_sentences(_own_text(message))):
            verdict = _judge(sentence, wanted, known)
            if verdict is not None:
                return verdict, sentence
    return None, ""
