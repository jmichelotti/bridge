"""Did the operator ask for this model in their own words? (ON-039)

Pure text rules. When they are not sure, the answer is None and Bridge asks with a card, so a miss costs a click and
nothing else. They were tried on the sentences in ``tests/test_helper_words.py`` and on the operator's own notes.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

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


_NEAR = 6  # words allowed between the asking word and the name
_ASKING = {"ask", "use", "have", "let", "get", "tell", "give", "send", "hand", "run", "consult", "try", "want"}
_DIRECT = {"ask", "use", "have", "let", "get", "tell", "consult"}  # right before a harness's name, when no model is named
_TELLING = {"we", "they", "it", "he", "she", "i", "who", "which", "that", "already", "currently", "is"}  # "we use GLM" tells, it does not ask
_MODAL = {"can", "could", "may", "might", "will", "would", "should"}
_WISH = {"like", "want", "need", "sure", "remember"}  # "I'd like to have GLM ..."
_REFUSING = set("not no never without stop avoid except don't dont doesn't won't can't cannot shouldn't isn't".split())
_REFUSING_PAIRS = {("instead", "of"), ("rather", "than"), ("no", "longer")}
# Words that may stand between a refusal and the name: "don't let GLM", "stop using anything through Vibe".
_BETWEEN = set(
    "use using ask asking let letting have having involve involving call calling send sending run running anything to the any of through via".split()
)
_DOUBT = re.compile(
    r"\b(should|could|would) (we|i|it|you)\b|\b(i|we|it|you) (should|could|would|might)\b|\bfor (example|instance)\b"
    r"|\be\.g\.|\bwhat if\b|\bsuch as\b|\bmaybe\b"
)
_WAIT = re.compile(
    r"\b(after|once|until|unless|before|when) i\b|\bi (approve|confirm|agree|say so)\b|\b(ask|check with) me\b"
    r"|\bmy (ok|okay|approval|permission|go)\b"
)
_WEB = re.compile(r"\b(research\w*|search\w*|look\w* up|web|online|internet)\b")
_VARIANTS = {"flash", "coder", "mini", "nano", "plus", "turbo", "pro", "air", "lite", "large", "small", "fast"}  # "DeepSeek V4.1 Pro" is not "Flash"
_GENERIC = _VARIANTS | {"code", "preview", "latest", "medium", "instruct", "thinking", "free", "high", "chat", "max", "big"}
_ROUTE = re.compile(r"\b(?:through|via|using)\s+(?:the\s+|my\s+|mistral\s+)?([a-z]+(?:\s+code\b)?)")
_VERSION = r"\d+(?:[.\-]\d+)*"


def _names_in(label: str) -> list[str]:
    """The words that name a model: "DeepSeek V4.1 Flash" -> ["deepseek"]."""
    words = (w.lower() for w in re.findall(r"[A-Za-z]{3,}", label.rsplit("/", 1)[-1]))
    return [w for w in words if w not in _GENERIC and not any(w in known for known in HARNESS_WORDS.values())]


def _own_text(message: str) -> str:
    """The message without code blocks, inline code, quoted lines and quotations."""
    text = re.sub(r"```.*?(```|\Z)", "\n", message, flags=re.S)
    text = re.sub(r"(?m)^\s*>.*$", "", re.sub(r"`[^`\n]*`", " ", text))
    return re.sub(r"[\"“][^\"“”\n]{0,400}[\"”]", " ", text).replace("’", "'")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[^a-z])|\n+", text) if s.strip()]


def _names_another_route(low: str, at: int, wanted: Wanted) -> bool:
    """"ask GLM 5.3 through Vibe" says nothing about GLM 5.3 on opencode. With several routes the one after the model counts."""
    routes = [(m.start(1), m[1]) for m in _ROUTE.finditer(low) if any(m[1].startswith(known) for known in HARNESS_WORDS.values())]
    named = next((name for pos, name in routes if pos > at), routes[0][1] if routes else None)
    return named is not None and not named.startswith(wanted.harness_names)


def _variant(label: str, name: str) -> tuple[str | None, set[str]]:
    """The version and the kind in a label: "DeepSeek V4.1 Flash 1214" -> ("4.1", {"flash"})."""
    low = label.lower()
    version = re.search(_VERSION, low.split(name, 1)[1])
    return version[0].replace("-", ".") if version else None, _VARIANTS & set(re.findall(r"[a-z]+", low))


def _find_model(low: str, wanted: Wanted) -> tuple[int | None, bool]:
    """Where the wanted model is named, and whether the sentence means something else by it: another version, kind or route."""
    for name in _names_in(wanted.model_label):
        m = re.search(rf"\b{re.escape(name)}(?![a-z])[\s\-_]*(?:v\s*)?({_VERSION})?", low)
        if m is None:
            continue
        said = m[1].replace("-", ".") if m[1] else None
        kinds: set[str] = set()
        for word in re.findall(r"[a-z]+", low[m.end() :]):
            if word not in _VARIANTS:
                break
            kinds.add(word)
        version, own_kinds = _variant(wanted.model_label, name)
        if (said and version and said != version) or not kinds <= own_kinds:
            return None, True
        if (said, kinds) != (version, own_kinds) and any(_variant(o, name) == (said, kinds) for o in wanted.others if name in _names_in(o)):
            return None, True  # "GLM 5.3" is a model of its own beside "GLM 5.3 Fast"
        return (None, True) if _names_another_route(low, m.start(), wanted) else (m.start(), False)
    return None, False


def _find_harness(low: str, wanted: Wanted) -> int | None:
    """Where the harness is named, in a sentence that names no other model."""
    m = next((m for h in wanted.harness_names if (m := re.search(rf"\b{re.escape(h)}\b", low))), None)
    if m is None or any(re.search(rf"\b{re.escape(n)}(?![a-z])", low) for label in wanted.others for n in _names_in(label)):
        return None
    return m.start()


def _asks(part: list[str], i: int) -> bool:
    """Whether the asking word at ``i`` is a request and not a report ("we use") or a possibility ("might use")."""
    before, two = part[i - 1] if i else "", part[i - 2] if i > 1 else ""
    if part[i] == "want":
        return True
    if before == "to":
        return two in _WISH
    if before in _MODAL:
        return two == "you"
    return before not in _TELLING


def _judge(sentence: str, wanted: Wanted) -> bool | None:
    low = sentence.lower()
    at, something_else = _find_model(low, wanted)
    by_model = at is not None
    if something_else:
        return None
    if at is None:
        at = _find_harness(low, wanted)
    if at is None:
        return None

    start = max((m.end() for m in re.finditer(r"[,;:()]|\s[-–]\s|\bbut\b|\band then\b", low[:at])), default=0)
    part = re.findall(r"[a-z']+", low[start:at])  # this part of the sentence, up to the name
    for i, word in enumerate(part):
        width = 2 if tuple(part[i : i + 2]) in _REFUSING_PAIRS else 1 if word in _REFUSING else 0
        if width and set(part[i + width :]) <= _BETWEEN:
            return False

    if by_model:
        found = [i for i, w in enumerate(part) if w in _ASKING and len(part) - i - 1 <= _NEAR]
    elif part and part[-1] in ("through", "via", "from"):
        found = [i for i, w in enumerate(part[:-1]) if w in _ASKING and len(part) - i - 2 <= _NEAR]
    else:
        found = [len(part) - 1] if part and part[-1] in _DIRECT else []
    if not any(_asks(part, i) for i in found):
        return None

    if _WAIT.search(low):
        return False
    if _DOUBT.search(low) and not re.match(r"(could|would) you\b", low):
        return None
    if low.endswith("?") and not re.match(r"(can|could|will|would) you\b", low):
        return None
    return True if not wanted.web or _WEB.search(low) else None


def asked_for(newest_first: Iterable[str], wanted: Wanted) -> tuple[bool | None, str]:
    """What the operator last said about asking this model, and in which sentence.

    True: asked for it. False: refused it, or wants to be asked first. None: said nothing that settles it.
    """
    for message in newest_first:
        for sentence in reversed(_sentences(_own_text(message))):
            verdict = _judge(sentence, wanted)
            if verdict is not None:
                return verdict, sentence
    return None, ""
