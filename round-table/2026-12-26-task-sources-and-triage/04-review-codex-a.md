---
schema: rt/1
thread: 2026-12-26-task-sources-and-triage
stage: "04"
role: review
participant: codex-a
responds_to: [03-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md
requests_response_from: []
independence: sequential
captured_at: 2026-12-26T21:36:35Z
authoritative_sources: [docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md, docs/superpowers/plans/2026-12-26-bridge-tasks-come-in.md, docs/superpowers/plans/2026-12-26-bridge-triage-agent.md, docs/superpowers/plans/2026-12-26-bridge-changes-go-back.md, bridge/session.py, bridge/manager.py, bridge/helpers.py, bridge/unsent.py, bridge/server.py, bridge/gui/js/app.js]
status: submitted
---

## Decision delta

- **Verdict:** Six earlier objections sustained. The revised sequencing is sound, but recovery still promises more than the specified operations provide.
- **Positions changed:** O2, O4, O6, O9, O11 and O12 resolved. O4 still requires the operator's explicit ruling.
- **Blockers:** O1, O3, O5, O7, O8, O10 and the new findings below.
- **Next action:** Correct the recovery and authority rules before approval. Refer the remaining risks to the operator.

## Body

I did not inspect any pending/ directory other than my own.

I authored none of the subject. D and P1–P3 denote the revised design and plans in frontmatter. Numbers are worktree lines. Dispositions concern the documents, not implementation.

## Objections

| ID | Class | Disposition and evidence |
|---|---|---|
| codex-a/O1 | safety | **Sustained.** D375–378, P3:91,95. The residual is understated. A reads X, B writes Y, A writes Z. A archives X, never Y. The 90-day promise cannot recover Y. No bound supports a tenth of a second. State that an unseen intervening edit can be permanently lost, remove the timing estimate and test overlapping reads before either write. Then only the operator's ruling remains. |
| codex-a/O2 | safety | **Resolved.** D353, P3:19,92. |
| codex-a/O3 | safety | **Sustained.** D371, P3:42,104–109. A creation succeeds without reply. Someone edits away its mark or moves it outside the share before recovery. A negative search creates a twin. Copying the mark can also make identity ambiguous. Persist the exact mark before POST. Require operator reconciliation on zero or multiple matches after an uncertain POST. |
| codex-a/O4 | safety | **Resolved, operator ruling pending.** D287–289,321,335,427 and P2:168–174 fairly state the remaining script risk. An operator-started turn can still execute an unapproved change through the script. The operator must accept that limitation or require stronger controls. |
| codex-a/O5 | safety | **Sustained.** P2:161,171–173, `session.py:760–773,818`. A failed send already logged the first message. Sending the restored offer draft can then count as the second, authorizing helpers. Keep offer origin through failed and uncertain attempts until acknowledged delivery. Test retry after restart. |
| codex-a/O6 | safety | **Resolved.** D193–194, P1:115–126,180,280. |
| codex-a/O7 | safety | **Sustained.** P3:75,117,121,132. `seen` covers the remote version only. A second window changes local A to C while the first still shows A versus B. Taking B can discard unseen C. Bind the choice to both displayed versions and reject either mismatch. |
| codex-a/O8 | safety | **Sustained.** P2:89–92,170–172, `manager.py:339–342`, `session.py:426–432,760–774,818`. Failed opens leave registered failed chats. Recovery equates existence with success. Send drops its success result and logging precedes acceptance. Persist edited text and launch phase before opening, distinguish failed opens, propagate send outcome and expose uncertain delivery for review without automatic resend. |
| codex-a/O9 | factual | **Resolved.** D170–188, P1:139–143,254–256. |
| codex-a/O10 | factual | **Sustained.** D329, P2:206–220, `session.py:776–782`. Crash after delivery before `checked_at` permits another check. Marking first risks a missing check. Reserve the check atomically, record its outcome, expose uncertainty after restart and withdraw the absolute guarantee. |
| codex-a/O11 | factual | **Resolved.** P2:45,76–108. |
| codex-a/O12 | preference | **Resolved.** D34–42,451. |
| codex-a/O13 | safety | **Sustained, new.** P1:142, P3:37,67,89. After import the phone adds underlining without changing Markdown. The final single-task read still requests only Markdown. A local text write can erase formatting. Recheck HTML eligibility on the final read, reject inconsistent snapshots and retain the draft. |
| codex-a/O14 | safety | **Sustained, new.** D357, P3:27,59,92. A repeating task completes, reopens and loses the reply. Its open bit equals the previous agreed value, so the pending tick can complete another occurrence. Persist uncertain ticks and require reconciliation before repeating one. |
| codex-a/O15 | safety | **Sustained, new.** P1:190,205–206,263, P2:113,167–168. A linked task from A remains visible after connecting B. Both can have number 198. A bare tool number can select the wrong task. Restrict source operations to the active source and reject stale offers or use source-qualified identifiers throughout. |
| codex-a/O16 | factual | **Sustained, new.** P2:19,160–161 contradict `helpers.py:1189–1190,919`. A permitted question helper is also a child of triage, with relation `helper` and origin `lead`. Exempt internal helpers from both overrides and test their existing identity. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Document changes and existing code paths | independent | Direct inspection of the cited lines, including `gui/js/app.js:646–705` and `unsent.py:52–67`. |
| Failure sequences and proposed remedies | inference | Interleavings and interface conflicts above. No tests or live probes run. |
| Vikunja source and API behaviour | not checked | D109–120. No network, private files or credentials inspected. |