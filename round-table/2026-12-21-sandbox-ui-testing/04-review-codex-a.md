---
schema: rt/1
thread: 2026-12-21-sandbox-ui-testing
stage: "04"
role: review
participant: codex-a
responds_to: [02-review-codex-a.md, 03-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md@733b60d
requests_response_from: []
independence: sequential
captured_at: 2026-12-21T15:08:14Z
authoritative_sources: [docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md, docs/spikes/sandbox-ui/probe_ws.py, bridge/server.py, bridge/gui/js/app.js, bridge/gui/js/ws.js, bridge/jobobject.py]
status: submitted
---

## Decision delta

- **Verdict:** Not ready for resolution: two sustained objections and one new factual objection.
- **Positions changed:** O3–O8 resolved as design objections; O1–O2 sustained with narrower remaining requirements.
- **Blockers:** Submitted-turn identity, acquisition cleanup, and the readiness frame mismatch.
- **Next action:** Operator/coordinator should address these three contracts before approving implementation.

## Body

I authored none of the revised subject. I did not inspect any pending/ directory other than my own. I read the released turns, the subject at `733b60d`, its diff against `ca5753c`, and `probe_ws.py`; no probes or tests were run. Resolving a design objection does not certify its future implementation.

## Objections

| ID | Class | Disposition | Basis and reason |
|---|---|---|---|
| codex-a/O1 | factual | sustained | **Independent:** §2 now observes wire events, but matches `user_message` by session/text without defining freshness or replay exclusion. `server.py:subscribe` serves records from `from_seq`; `ws.js` resubscribes, and `app.js` restarts subscriptions from 1 after gaps. Old matching messages can therefore arrive again. |
| codex-a/O2 | safety | sustained | **Inference:** §2 improves containment and cancellation but still describes artifacts for exceptions *inside* the block, without explicitly owning partial acquisition. Suspended creation also precedes job assignment, leaving an unassigned-process interval under hard termination. |
| codex-a/O3 | safety | resolved | **Independent:** §3 removes the supervisor, handles, idle lease, and PID-based cleanup. This removes the disputed lifecycle rather than leaving it underspecified. |
| codex-a/O4 | safety | resolved | **Independent:** §§1–2 define environment replacement, profile/process checks, descendant-switch removal, folder restrictions, and desktop-effect limitations. **Not checked:** the timing and effectiveness of removal; §6 makes child-environment verification an acceptance requirement. |
| codex-a/O5 | factual | resolved | **Independent:** §§1 and 6 specify separate identity, taskbar handling, acceptance checks, and disclose Windows 11 as unverified. This closes the design requirement, not platform validation. The historical “whole run” focus-table wording should still say “sampled observations”; neither the original probe nor 50 ms sampling proves uninterrupted preservation. |
| codex-a/O6 | factual | resolved | **Independent:** §4 now requires partial rendered streaming, distinct permission outcomes, rendered answers, fast/failure cases, layout reset, and stronger geometry checks. It also retains overlapping coverage. |
| codex-a/O7 | factual | resolved | **Independent:** §2 specifies response/event routing, disconnect failure, deadlines, and an observed reload. `probe_ws.py` supports the mechanism structurally; its thrown error occurs after readiness, so actual bootstrap-error sensitivity remains an implementation acceptance check. |
| codex-a/O8 | factual | resolved | **Independent:** §2 provides an owned `restart()` lifecycle preserving data/work while renewing the job and CDP discovery. |
| codex-a/O9 | factual | open | **Independent:** §2 waits for a `sessions` frame, but initial loading uses a `list` RPC whose result is inside a `reply` frame; a fresh, unchanged sandbox need not emit a `sessions` broadcast. |

### Remaining closure requirements

**O1:** Preserve a pre-action observation boundary and distinguish newly dispatched records from historical/replayed records using session, sequence, incarnation/connection context as appropriate. Register observation before input, retain completion even when it precedes the caller's wait, and define bounded-buffer overflow as an explicit failure rather than silent evidence loss. Serialize indistinguishable sends or define their correlation. Exercise identical prompts twice—already required by the permission scenario—plus history replay, an immediate turn, and a queued turn. The synthesis's “No baselines” claim is too strong: removing store baselines does not remove the need to distinguish old evidence from this submission.

**O2:** State that the cleanup scope begins with the first acquired resource and covers failed context entry, readiness timeout, restart failure, and cancellation during launch. Add those failure-injection checks; block exceptions alone are insufficient. Also close the create-before-assignment hard-kill interval, or explicitly narrow the guarantee and disclose that a suspended process can remain. Suspension prevents child execution; it does not itself establish job membership. This is a lifecycle inference, not a reproduced leak.

**O9:** Match the successful initial `list` reply through its outgoing RPC ID, together with successful harness/settings initialization and readiness of the current document. Do not require an unsolicited broadcast. `server.py:_dispatch('list')` returns `{sessions: ...}`; `handle_ws` wraps it as `type: reply`. `_push_sessions` broadcasts on changes. `app.js` awaits the three initial RPCs, but exposes `window.__bridge` even after its catch branch. Therefore hook existence alone also cannot distinguish successful boot from a handled initialization failure. Check an empty sandbox and a refused initialization RPC.

## Material claims

The dispositions above identify independently inspected contracts and source evidence. The revised launch timing, live frame capture, and reload timing are **accepted** reports from the coordinator, not independently reproduced. Windows 11 behavior, switch-removal timing, and hard-kill containment remain **not checked**. No additional authority was taken from the released turns.
