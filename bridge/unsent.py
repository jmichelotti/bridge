"""Text that is typed into a chat and not sent yet (ON-040).

The page tells it while the operator types, so it outlives what the page does not: another chat
opened in the same pane, the window's engine dying, Bridge starting again. The page's own storage
would not do: it belongs to one port, which is another one at every start, and is written late.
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
# A chat that is not there yet: the new-chat box of the nth pane.
_NEW_CHAT = re.compile(r"new:[0-9]{1,2}")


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

    def texts(self, chats: Container[str]) -> dict[str, str]:
        """What is unsent in these chats and in the boxes for a new one."""
        return {key: text for key, text in self._texts.items() if key in chats or is_new_chat(key)}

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
            tmp.write_text(json.dumps(self._texts, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            os.replace(tmp, self._path)
        except OSError as exc:
            logger.warning("Unsent text could not be saved: %s", exc)
