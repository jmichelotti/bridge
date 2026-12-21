# Sandbox UI spikes (ON-025, 2026-12-21)

Throwaway probes behind `docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md`.
Reference only: they are not the helper, have no tests, and are not kept working.

| Script | What it measured |
|---|---|
| `probe.py` | Port `0` + `DevToolsActivePort`, launch-to-ready, `Runtime.evaluate` and screenshot latency; `Browser.close` does not end the app |
| `probe2.py` | A whole fake turn (`long`) driven with real input events, waiting on `window.__bridge.store`; graceful close with `WM_CLOSE` and a process-tree check |
| `probe3.py` + `pw.mjs` | The same turn through `playwright-core` `connectOverCDP` (installed in a scratch folder only) |
| `drv.py`, `shots.py` | Spike driver; six ground-truth screenshots (three clean states, three CSS breaks injected over CDP) |
| `frontier.py` | One `claude -p` turn per screenshot (image inline, tools off) for Haiku and Opus |
| `local.py` | One local vision model through the operator's local-model launcher's dsh `acp` profile, a fresh ACP session per screenshot |
| `offscreen_launch.py`, `probe_off.py`, `probe_focus.py` | Window at `x=y=-32000` (monkeypatched, no Bridge change): rendering, streaming, screenshot, focus |
| `probe_ws.py` | Server WebSocket frames seen over CDP (`Network`), boot errors caught by reloading after attach |
| `probe_sec.py` | Debugging-port bind address; replacing `pywebview.api.pick_folder` from the page |

Screenshots, raw result files and launcher logs are not committed: they carry the machine's user
path and private host details.
