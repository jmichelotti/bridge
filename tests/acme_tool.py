"""Acme Coder, a made-up tool: Bridge with one adapter more, and no file of bridge/ changed.

Start it as this program, never with `--start` or plain `bridge`, which start another process without Acme:

    python tests/acme_tool.py --data-dir <scratch folder> --background [--phone-keys <file>]

`--fake` is given by itself; `--until-closed` or `--browser` work in the place of `--background`. It is left with
`bridge --quit --data-dir <scratch folder>`. It has one model, no effort and no modes, costs nothing and is
"Loading its model" for its first five seconds. A message `perm` makes it ask a permission, `question` a question and
`plan` a plan; anything else it answers like the fake tool.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

from bridge.about_tools import About
from bridge.adapters.fake import FakeAdapter, FakeAdapterSession
from bridge.events import Event

LOADING_S = 5.0


class _Session(FakeAdapterSession):
    def _options_event(self) -> Event:
        model = {"name": "model", "label": "Model", "value": "acme-1", "choices": [{"value": "acme-1", "label": "Acme One"}], "midsession": False}
        return Event("options", {"options": [model]})

    def _usage_event(self, turn_id: str) -> Event:
        event = super()._usage_event(turn_id)
        return Event("usage", {**event.data, "model": "acme-1", "dollars": 0.0}, turn_id=turn_id)


class AcmeAdapter(FakeAdapter):
    def __init__(self) -> None:
        super().__init__(name="acme", images=False, app_rules=False)
        self.about = About("Acme Coder", "AC", None, "nothing", "Costs nothing")
        self._since = time.monotonic()

    def ready(self) -> tuple[str, str | None]:
        return ("loading", "Loading its model") if time.monotonic() - self._since < LOADING_S else ("ready", None)

    async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit: Any, **_more: Any) -> _Session:
        session = _Session(folder, {"model": "acme-1"}, resume_id, emit, None)
        self.opened.append(session)
        await session._emit_initial()
        return session


def main(argv: list[str]) -> int:
    from bridge import app, service

    built_in = service.resolve_adapters

    def _with_acme(**how: Any) -> Any:
        adapters, unavailable = built_in(**how)
        return {**adapters, "acme": AcmeAdapter()}, unavailable

    service.resolve_adapters = _with_acme
    return app.main(["--fake", *argv])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
