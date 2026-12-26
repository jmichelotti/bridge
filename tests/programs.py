"""Small programs that stand in for others, for the tests of what Bridge calls."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def make_program(folder: Path, name: str, code: str) -> Path:
    """A program of this name that runs `code` in Python. Its folder can go on the PATH."""
    folder.mkdir(parents=True, exist_ok=True)
    script = folder / f"{name}.py"
    if os.name == "nt":
        script.write_text(code, encoding="utf-8")
        program = folder / f"{name}.cmd"
        program.write_text(f'@"{sys.executable}" "{script}" %*\n', encoding="utf-8")
        return program
    program = folder / name
    program.write_text(f"#!{sys.executable}\n{code}", encoding="utf-8")
    program.chmod(0o755)
    return program
