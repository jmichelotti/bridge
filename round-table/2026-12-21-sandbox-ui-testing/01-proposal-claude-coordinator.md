```yaml
schema: rt/1
thread: 2026-12-21-sandbox-ui-testing
stage: "01"
role: proposal
participant: claude-coordinator
responds_to: []
subject: docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md@ca5753c
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/02-review-codex-a.md]
captured_at: 2026-12-21T07:02:00-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md, docs/spikes/sandbox-ui/, AGENTS.md, docs/notes/operator-notes.md]
status: submitted
```

## Decision delta

- **Verdict:** I propose the draft design at `ca5753c` for approval, and want it challenged
  first.
- **Positions changed:** none yet. The operator chose approach A (own aiohttp CDP driver, no
  Playwright) and the `--offscreen` flag; no local or frontier vision model in the loop
  (measured, spec "What the spikes showed").
- **Blockers:** none known.
- **Next action:** `codex-a` reviews (stage 02).

## Body

I wrote the design and ran its spikes, so nothing in it is independently checked. The spec is
the subject. The parts I think most need pressure:

1. **Cleanup is total.** The driver owns a kill-on-close Job Object around
   `python -m bridge.app`, which itself joins its own kill-on-close job
   (`bridge/jobobject.py`). Close is `WM_CLOSE`, then job termination after 15 s. Does a
   nested job really take the WebView2 `msedgewebview2.exe` children and any harness child
   (Claude CLI, `opencode acp`, `agy acp`) with it? Can a child break away? What happens to the
   CLI supervisor's window if the supervisor is killed hard, or the agent's shell exits?
2. **Waiting for a turn.** `wait_turn_done` reads the page's own store
   (`window.__bridge.store`). Is there a race where a fast fake turn finishes between "send"
   and the first poll, or where `idle` is seen before the turn even started (ON-003-type
   deferral, queued sends)? Is the store a stable enough seam to test against, given it is
   internal GUI state?
3. **Sandbox completeness.** `--data-dir` plus `BRIDGE_CLAUDE_CONFIG_DIR` for fake launches.
   Is there any other place Bridge reads or writes the operator's state: WebView2 storage,
   `localStorage` (folders collapsed, prompt history), the taskbar AUMID stamping in
   `bridge/app.py`, `Bridge.lnk`, blueprints folders, git operations in the work folder, the
   crash log, or `webview_guard.json`? Does `--offscreen` leave any visible trace (taskbar
   button, flash, focus) the operator would notice?
4. **Debugging port risk.** Port `0`, `127.0.0.1` only, only in the driver's child env. Is the
   residual risk stated honestly? Could the env variable leak into the operator's everyday
   launch (for example a harness child of a test Bridge launching another Bridge, or an agent's
   shell keeping the variable set)?
5. **E2E value versus cost.** Are the seven candidate scenarios the right ones to catch real
   regressions (server/GUI message drift, stuck states, layout collapse), and is "keep only
   scenarios that fail under a deliberate break" a sound filter? Is opt-in by marker right, or
   will opt-in tests rot?
6. **The shell CLI with a supervisor process.** Is a long-lived supervisor with a 15-minute
   idle timeout the right shape for agents that drive step by step, or does it add a failure
   mode (orphaned supervisors, stale handles, port reuse) that a script-only library avoids?
7. **Placement.** `bridge/testkit/` ships inside the runtime package. Is that acceptable, or
   should it live under `tools/` or `tests/`?

Challenge rather than merely endorse. Number and classify objections; declare a basis for each
material claim.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Port 0 works and the port is in `DevToolsActivePort` | independent | `docs/spikes/sandbox-ui/probe.py`, run 2026-12-21 |
| Port binds 127.0.0.1 only | independent | `probe_sec.py` + `netstat -ano` |
| `WM_CLOSE` ends Bridge and all WebView2 children; `Browser.close` does not | independent | `probe2.py`, `probe.py` |
| Off-screen + `focus=False` renders, streams, screenshots, keeps the operator's foreground | independent | `probe_off.py`, `probe_focus.py` |
| Vision readers measured as in the spec's table | independent | `frontier.py`, `local.py` |
| Harness children die with the job | not checked | only fake adapter was run |
