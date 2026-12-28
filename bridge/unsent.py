"""Text that is typed into a chat and not sent yet (ON-040).

The page tells it while the operator types, so it outlives what the page does not: another chat
opened in the same pane, the window's engine dying, Bridge starting again. The page's own storage
would not do: it belongs to one port, which is another one at every start, and is written late.

A text is kept under the id of its chat. The box for a chat that does not exist yet has an id of
its own, made up by the page ("new:<id>"), which stays with it when panes move or close.

What the page itself remembers, such as its theme, is kept in the same way in a file of its own
(`page.json`, ON-049).
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Container
from pathlib import Path

logger = logging.getLogger(__name__)

# A text longer than this is not written to disk again and again while somebody edits it.
MAX_CHARS = 200_000
_NEW_CHAT = re.compile(r"new:[0-9a-z]{1,32}")


def is_new_chat(key: str) -> bool:
    return _NEW_CHAT.fullmatch(key) is not None


class Unsent:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._texts = self._load()

    def _load(self) -> dict[str, str]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {key: text for key, text in raw.items() if isinstance(text, str) and text}

    def in_chats(self, chats: Container[str]) -> dict[str, str]:
        return {key: text for key, text in self._texts.items() if key in chats}

    def in_new_chats(self) -> dict[str, str]:
        """The texts of the boxes for a new chat, the one that was begun first coming first."""
        return {key: text for key, text in self._texts.items() if is_new_chat(key)}

    def keep(self, key: str, text: str) -> None:
        if not text.strip() or len(text) > MAX_CHARS:
            text = ""
        if text == self._texts.get(key, ""):
            return
        if text:
            self._texts[key] = text
        else:
            del self._texts[key]
        tmp = self._path.with_name(f"{self._path.name}.tmp")
        try:
            # Plain ASCII: half an emoji, from a paste that was cut off, has no form in UTF-8.
            tmp.write_text(json.dumps(self._texts, indent=1) + "\n", encoding="ascii")
            os.replace(tmp, self._path)
        except OSError as exc:
            logger.warning("%s could not be saved: %s", self._path.name, exc)
