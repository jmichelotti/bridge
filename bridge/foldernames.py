"""Which folder on this computer a name means (ON-047).

A task from elsewhere names its folder by the folder's own name, because on another computer the same folder lies in
another place. A name can mean a pinned folder, one that an item of the Backlog stands in, or a repository right beside
a pinned one, in this order.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path


class FolderNames:
    def __init__(self, pinned: Callable[[], Iterable[str]], used: Callable[[], Iterable[str]]) -> None:
        self._pinned, self._used = pinned, used
        self._beside: dict[Path, list[Path]] = {}  # the repositories in each folder that holds a pinned one, as the last scan found them
        self._held: dict[str, Path] | None = None

    def scan(self) -> None:
        """Look beside the pinned folders again. Only this waits for a disk, and a drive that cannot be reached can take a
        minute, so it is called in a thread."""
        self._beside = {parent: _repositories(parent) for parent in {Path(p).parent for p in self._pinned()}}

    @contextmanager
    def held(self) -> Iterator[None]:
        """Work out the folders once for all the names that are looked up meanwhile."""
        self._held = self.here()
        try:
            yield
        finally:
            self._held = None

    def here(self) -> dict[str, Path]:
        """Each name as it is written, and its folder. Of names that differ only in case, the first counts."""
        if self._held is not None:
            return self._held
        pinned = [Path(p) for p in self._pinned()]
        beside = [folder for parent in dict.fromkeys(folder.parent for folder in pinned) for folder in self._beside.get(parent, ())]
        found: dict[str, tuple[str, Path]] = {}
        for folder in (*pinned, *(Path(p) for p in self._used()), *beside):
            if folder.name:
                found.setdefault(folder.name.casefold(), (folder.name, folder))
        return dict(found.values())

    def find(self, name: str) -> Path | None:
        return self._first(name, str.casefold)

    def find_loose(self, name: str) -> Path | None:
        """By letters and digits alone, for a name that was not made for a folder: "Demo App" finds demo-app."""
        return self._first(name, _letters)

    def _first(self, name: str, alike: Callable[[str], str]) -> Path | None:
        wanted = alike(name)
        return next((folder for known, folder in self.here().items() if alike(known) == wanted), None) if wanted else None


def name_of(folder: str | Path | None) -> str:
    """The last part of its path, "" for none."""
    return Path(folder).name if folder else ""


def _letters(name: str) -> str:
    return "".join(c for c in name.casefold() if c.isalnum())


def _repositories(folder: Path) -> list[Path]:
    """Those in this folder, but for hidden ones: they are tools, not projects."""
    try:
        with os.scandir(folder) as entries:
            return [folder / name for name in sorted(e.name for e in entries if e.name[0] != "." and os.path.exists(os.path.join(e.path, ".git")))]
    except OSError:
        return []
