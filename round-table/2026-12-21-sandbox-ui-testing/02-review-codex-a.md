---
schema: rt/1
thread: 2026-12-21-sandbox-ui-testing
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md@ca5753c
requests_response_from: [claude-coordinator]
expected_response_paths: [03-synthesis-claude-coordinator.md]
independence: sequential
captured_at: 2026-12-21T15:03:16Z
authoritative_sources: [docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md, docs/spikes/sandbox-ui/, AGENTS.md, docs/notes/operator-notes.md, bridge/, tests/, pyproject.toml]
status: submitted
---

## Decision delta

- **Verdict:** Revise before approval; the approach is viable, but important guarantees lack implementable contracts.
- **Positions changed:** None previously submitted. Accept approach A and the off-screen flag; no request to reverse either operator choice.
- **Blockers:** O1–O8 below, especially completion tracking, failure cleanup, and supervisor ownership.
- **Next action:** Coordinator dispositions the objections and incorporates explicit acceptance checks into the design.

## Body

I authored none of the subject. I did not inspect any pending/ directory other than my own. No probes or tests were run; this is source review. Source was read at working HEAD `befb31d`; `git diff --name-only ca5753c -- bridge tests pyproject.toml` reported no differences, with a global-ignore permission warning.

Proposal points 1–6 are addressed below. For point 7, **accepted**: `bridge/testkit/` is reasonable given the import/CLI requirement and unchanged dependencies; `pyproject.toml` packages `bridge`. Opt-in tests plus the proposed required UI-change invocation are also acceptable, provided skips are reported distinctly from successful execution.

### O1 — Completion tracking is not defined by the current store

**Independent:** `store.js:798` retains `turn_done` records only for interrupted/failed turns. Counting completed normal turns in `log.records`, the design's example, therefore fails. `lastTurnEnded` can remain `normal` across successive turns; `session.py:_append` updates `last_active_at` for activity, not exclusively completion.

Require an observable completion sequence associated with the submitted turn, including session/incarnation and queued-send semantics. Define how a new draft acquires its baseline before sending, and how separate CLI commands retain it. Check immediate echo, deferred start, two successive turns, queued sends, and failure. Merely seeing “not working” must not mean success.

### O2 — Cleanup must cover acquisition and cancellation

**Inference from design §2 and `jobobject.py`:** “started inside a Job Object” leaves the spawn/assignment ordering unspecified. Assigning an already running child creates an ownership gap. The existing helper assigns only its current process; it is not the proposed launcher.

Specify containment before child execution, non-inherited ownership handles, and fail-closed assignment. Cleanup must cover partial launch, failed context entry, cancellation, broken CDP, and exceptions during artifact capture. Artifact collection needs its own deadline and must never prevent termination. Validate supervisor hard-kill and nested child/grandchild cleanup using harmless processes, then WebView2. `test_jobobject.py` covers a simpler parent-kill case; it does not establish these guarantees.

### O3 — Handle files are insufficient lifecycle authority

**Inference from §3:** Independent commands connecting directly cannot automatically maintain the supervisor's idle clock, persistent error collection, or turn baselines. A stale port/PID can identify another process after reuse.

Specify supervisor IPC, command serialization, activity refresh, and lifetime identity validation. Commands should fail closed when the owning supervisor is gone. `close --all` must never kill from bare stored PIDs or delete paths merely because a matching handle file exists. Define shell-exit behavior explicitly: the proposed idle lease permits a forgotten window to survive for 15 minutes, which qualifies the “always cleaned up” claim.

### O4 — Isolation and debugging scope are overstated

**Independent:** `opencode.py:_launch_env` copies `os.environ`; child-only injection does not mean Bridge-only inheritance. **Inference:** a real harness can pass the debugging environment to descendants. The launcher also preserves arbitrary inherited WebView2 arguments while appending its own.

Require a defined environment policy for conflicting debug/profile settings and verification of the effective profile/listener. Specify how real harness descendants avoid inheriting test debugging configuration, or disclose that limitation. Scope “sandboxed” to isolated Bridge state: `app.py:_JsApi` still exposes external openers and native file dialogs, and caller-supplied folders are not confined. Fake mode removes real adapters, not those desktop effects. Tests should use scratch folders and avoid or stub those boundaries.

### O5 — “Never in the way” exceeds the evidence

**Independent:** `probe_focus.py` samples foreground state before launch, after launch, and after a turn; it does not establish uninterrupted focus preservation. Spikes report Windows 10, whereas `AGENTS.md` targets Windows 11. `app.py` stamps the normal `Bridge.Desktop` identity and everyday relaunch command.

Require Windows 11 acceptance checks with an everyday Bridge already open: launch, permission request, typing, close, and supervisor failure. Check transient activation and taskbar effects. The optional decision to leave a taskbar button should be an explicit operator-visible limitation, not an unconditional “never in the way” guarantee. I support the off-screen flag; this objection concerns validation and shared taskbar identity.

### O6 — Candidate assertions can pass broken behavior

**Inference from §4 and independent inspection of `fake.py`:** Final `chunk 40` plus idle does not prove streaming; Allow and Deny both terminate normally, so termination alone cannot distinguish them. A module-scoped sandbox also retains panes and logs across tests.

Require intermediate rendered streaming output, distinct allow/deny outcomes, the selected question answer, and session-scoped assertions. Reset layout/focus and check accumulated errors after each scenario. Geometry needs positive dimensions and clipping checks, not presence alone. Use deliberate breaks to demonstrate sensitivity, but do not discard valuable integration coverage merely because another test also detects the break. Include fast-turn and failure-path coverage, not only the slow `long` path.

### O7 — CDP event collection needs a transport contract

**Independent:** `drv.py:call` discards every message whose ID differs from its current request. Copying that pattern loses unsolicited errors and conflicts with concurrent calls.

Specify one receiver that routes responses and retains events, rejects outstanding calls on disconnect, and bounds waits. Define startup-error coverage: attaching after navigation is not evidence of collecting errors “from the start.” Check interleaved responses/events and bootstrap failures with the fake endpoint and real-window acceptance tests.

### O8 — Restart scenario lacks a supported lifecycle

**Independent:** §2 always creates a new scratch root and normally deletes it on close; the published API has no reopen-existing-data operation, while §4 requires precisely that.

Define an owned restart operation that preserves data/work, refreshes CDP discovery and process identity, and performs final cleanup. Do not leave builders to improvise arbitrary data-directory reuse around the real-data refusal rule.

## Objections

| ID | Class | Status |
|---|---|---|
| codex-a/O1 | factual | open |
| codex-a/O2 | safety | open |
| codex-a/O3 | safety | open |
| codex-a/O4 | safety | open |
| codex-a/O5 | factual | open |
| codex-a/O6 | factual | open |
| codex-a/O7 | factual | open |
| codex-a/O8 | factual | open |

## Material claims

Each objection declares its basis and evidence above. Reported spike timings and loopback binding are **accepted** from the subject, not independently reproduced. Real-harness cleanup, Windows 11 desktop behavior, and the complete 45-second suite budget are **not checked**; approval should not describe them as verified.
