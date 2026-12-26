"""Example paths in the form of the system the tests run on (ON-044). Nothing is there."""

import os
from pathlib import Path

if os.name == "nt":
    REPO, OTHER, FILE = "E:\\dev\\my-repo", "E:\\dev\\other", "E:\\dev\\my-repo\\src\\a.py"
else:
    REPO, OTHER, FILE = "/home/op/dev/my-repo", "/home/op/dev/other", "/home/op/dev/my-repo/src/a.py"


def link_folder(at: Path, to: Path) -> None:
    """A folder that leads to another one: a junction on Windows, which needs no rights, and a link elsewhere."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)
