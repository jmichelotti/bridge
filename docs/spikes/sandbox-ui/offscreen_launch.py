"""Scratch: run bridge.app with the window created off-screen (monkeypatched), to test rendering."""
import sys
import webview

_orig = webview.create_window


def _patched(*a, **kw):
    kw.update(x=-32000, y=-32000, focus=False)
    return _orig(*a, **kw)


webview.create_window = _patched
import bridge.app  # noqa: E402

bridge.app.webview.create_window = _patched
raise SystemExit(bridge.app.main(sys.argv[1:]))
