"""Where tasks come from besides Bridge itself (ON-047): what a source is, and where its key lies.

A source is a class that fulfils `TaskSource` and has a line in `SOURCES`. What one of them calls things stays in its
own file; the Backlog asks for its label and for what it takes back, never for its name.
"""

from __future__ import annotations

import importlib
import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class Place:
    """A project there, and where it lies. `folder` is the name the source gives for it, "" when it says none."""

    key: str
    title: str
    parent: str | None = None
    folder: str = ""
    archived: bool = False


@dataclass(frozen=True)
class Task:
    key: str
    url: str
    place: str
    title: str
    text: str = ""  # Markdown
    done: bool = False
    priority: str | None = None  # in the Backlog's words
    folder: str = ""  # the name that its tag gives
    tags: tuple[str, ...] = ()  # the others
    stage: str = ""  # the source's word for where it stands, "" when nobody has begun
    made: float = 0.0
    raw: Any = field(default=None, repr=False, compare=False)  # what the source itself needs again


class SourceError(Exception):
    """Its text is a sentence for the operator. The key is never in it."""


class NoAnswer(SourceError):
    """Nobody answered. A change may have arrived or not, unless not even the connection was there (`begun` is False)."""

    def __init__(self, said: str, *, begun: bool = True) -> None:
        super().__init__(said)
        self.begun = begun


class NotNow(NoAnswer):
    """It answered this one request with an error of its own. Others may work."""


class KeyProblem(SourceError):
    """There is no key, or it is refused."""


class NotTaken(SourceError):
    """This one change is refused, and would be again."""


class NotAllowed(NotTaken):
    """It is refused because the key lacks a permission."""


class TaskSource(Protocol):
    id: str  # with the address in it: two addresses are two sources
    label: str
    address: str  # its key goes nowhere else
    takes: frozenset[str]  # what it takes back, such as "folder"; everything else is read-only in Bridge

    async def greet(self) -> None:
        """An error when such a source is not at this address. Asked without the key, before the key goes there for the first time."""

    async def places(self) -> list[Place]: ...

    async def folder_names(self) -> list[str]:
        """The folders that have a tag there, also those of other computers."""

    async def open_tasks(self) -> list[Task]:
        """All of them, or an error. Never a part."""

    async def task(self, key: str) -> Task | None:
        """None when it cannot be seen any more."""

    async def set_folder(self, task: Task, name: str) -> Task:
        """Tag it with this folder and no other, "" for none, and give it back as it is now."""

    async def close(self) -> None: ...


SOURCES = {"vikunja": ("Vikunja", "bridge.vikunja", "Vikunja")}  # its label, its module and its class


class Keys:
    """Address and key of each source, together in a file that only the operator can read.

    A key goes to the address it was entered for and to no other, so whoever asks for one says for which.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def save(self, kind: str, address: str, key: str) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        new = self._folder / f".{kind}.{uuid.uuid4().hex}"
        try:
            with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
                json.dump({"address": address, "key": key}, file, indent=2)
            os.replace(new, self._folder / f"{kind}.json")
        finally:
            new.unlink(missing_ok=True)

    def address(self, kind: str) -> str | None:
        return self._kept(kind)[0] or None

    def key_for(self, kind: str, address: str) -> str:
        kept, key = self._kept(kind)
        if not kept or not key:
            raise KeyProblem(f"There is no key for {SOURCES[kind][0]}. Enter it in Settings.")
        if kept != address:
            raise KeyProblem("The key was entered for another address. Enter the one for this address in Settings.")
        return key

    def _kept(self, kind: str) -> tuple[str, str]:
        try:
            kept = json.loads((self._folder / f"{kind}.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return "", ""
        values = [kept.get(name) if isinstance(kept, dict) else None for name in ("address", "key")]
        address, key = (value.strip() if isinstance(value, str) else "" for value in values)
        return address.rstrip("/"), key


class Entered(Keys):
    """An address and a key as the operator has just entered them, for the one source that tries them. Nothing is kept."""

    def __init__(self, address: str, key: str) -> None:
        self._address, self._key = address, key.strip()

    def address(self, kind: str) -> str | None:
        return self._address

    def key_for(self, kind: str, address: str) -> str:
        return self._key  # `address` is what the source has made of the one that was typed


def help_for(kind: str) -> str:
    """How the operator gets a key for it."""
    return importlib.import_module(SOURCES[kind][1]).HELP


def make(kind: str, keys: Keys) -> TaskSource:
    if kind not in SOURCES:
        raise SourceError(f"Bridge knows no task source called {kind!r}.")
    _, module, name = SOURCES[kind]
    return getattr(importlib.import_module(module), name)(keys)
