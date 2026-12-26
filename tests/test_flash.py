import os
import time
import uuid

import pytest

if os.name != "nt":
    pytest.skip("Windows: the taskbar button and the window's handle", allow_module_level=True)

import tkinter as tk

from bridge.flash import find_window, flash_window, is_foreground, show_window


def _window() -> tk.Tk:
    """On a busy machine Tcl now and then cannot read its own start file."""
    for left in reversed(range(5)):
        try:
            return tk.Tk()
        except tk.TclError:
            if not left:
                raise
            time.sleep(0.5)
    raise AssertionError


def test_flash_noop_for_zero():
    assert is_foreground(0) is False
    flash_window(0)  # must not raise


def test_find_window_finds_a_real_window():
    title = f"bridge-test-{uuid.uuid4().hex[:8]}"
    root = _window()
    try:
        root.title(title)
        root.geometry("120x80+-32000+-32000")
        root.update()
        hwnd = find_window(title)
        assert hwnd != 0
    finally:
        root.destroy()
    assert find_window(title) == 0


def test_show_window_only_of_a_process_that_shows_one():
    title = f"bridge-test-{uuid.uuid4().hex[:8]}"
    root = _window()
    try:
        root.title(title)
        root.geometry("120x80+-32000+-32000")
        root.withdraw()
        root.update()
        assert show_window(title, os.getpid()) is False  # there is one, but it is not to be seen yet
        root.deiconify()
        root.update()
        assert show_window(title, os.getpid()) is True
        assert show_window(title, 4) is False  # somebody else's
    finally:
        root.destroy()
    assert show_window(title, os.getpid()) is False
