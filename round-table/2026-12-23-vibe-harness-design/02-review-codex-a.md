---
schema: rt/1
thread: 2026-12-23-vibe-harness-design
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md@28bdd0f
requests_response_from: []
independence: sequential
captured_at: 2026-12-23T06:41:41-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md@28bdd0f, docs/notes/operator-notes.md@28bdd0f, bridge/session.py@28bdd0f, bridge/adapters/acp.py@28bdd0f, bridge/adapters/codex.py@28bdd0f, round-table/2026-12-22-codex-harness-design/02-review-codex-a.md@28bdd0f, round-table/2026-12-22-codex-harness-code/02-review-codex-a.md@28bdd0f]
status: submitted
---

## Decision delta

- **Verdict:** Revise before building. Retain the app-server choice.
- **Positions changed:** None. This is my first review.
- **Blockers:** Resume authorization, inherited shell permissions, blueprint scope, and turn lifecycle.
- **Next action:** Specify the failure behavior and regression cases below before implementation. Leave unsupported restrictions or unsafe resume paths unavailable.

## Body

I did not inspect any pending/ directory other than my own.

I authored none of the subject design. I reviewed the pinned repository sources without live probes. The coordinator's Vibe observations are accepted evidence, including their stated limits.

### 1–2. Acting without a card and resume

**O1.** Supply an operator configuration with the shell permission `always` and an allowlist containing `ssh`. The proposed override removes the entry but preserves `always`. The runtime bypass check can still pass. The reported probe replaced a repo's `always` setting, which does not establish safety when Bridge itself supplies that setting. Force an asking shell policy and constrain inherited exceptions to demonstrated safe forms. Test `ssh`, commit and push under that configuration.

**O2.** Kill a session at an approval, resume in Accept edits, and delay `config/model/write` by two seconds. Opening step 3 puts that round trip before step 4's interrupt. The observed automatic continuation can spend allowance or execute a permitted edit without a callback. Moving Interrupt earlier reduces the race but provides no ordering guarantee against server execution. Require a demonstrably inert resume or decline recovery of potentially running sessions unless the operator explicitly authorizes continuation. A timeout cannot undo a write.

### 3. Session states

**O3.** Send A, queue B, receive `failed` for A. Passing `ended=failed` through closes the adapter. Mapping to `normal` sends B immediately. Specify a recoverable failure path that closes outstanding cards, retains B for deliberate sending, and returns idle. Reserve terminal failure for a dead session.

**O4.** Deliver a child's `callback/call`, its cancellation history patch and child completion in one buffered batch. ACP schedules the request handler separately. Cancellation can see no registered card, then the handler can open one after completion. Record cancellation even before registration, key by session and callback, and reject late handlers. Close remaining blocking cards before normal completion can dispatch queued work.

**O5.** Parent completes while a child waits for approval. Interrupt now receives parent `conflict`. If that exception aborts the sequence, the child survives. Issue child interruption independently, reconcile running children, and wait for their terminal states before releasing the queue. Test the parent finishing just before Interrupt and a child starting during cancellation.

**O6.** A completion notification handler awaits `session/subagents/read` for final usage. The reply sits behind that handler in ACP's single consumer. The same problem applies to `account/read`. Finalize in a separate task, retaining ownership of the turn through accounting, then clear it before emitting `turn_done`. Give `/compact` its own completion and error path without awaiting a nonexistent turn notification.

### 4. Processes

**O7.** Start a shell which launches a long-running wrapper which launches a worker. Interrupt kills the shell. Only the wrapper has lost its parent at the snapshot. Killing it creates another orphan after enumeration. Conversely, an earlier background launcher that exits during the interrupt window makes its unrelated worker eligible. Track command ownership and terminate the affected subtree, or explicitly choose session-wide shutdown when ownership is unknowable. Test both trees concurrently.

### 5. Usage

**O8.** Start with 100 tokens accumulated, add 40 at model A's price, apply a pending switch to B, then add 60 at B's price. A final delta of 100 and B's price cannot reconstruct the cost. Capture priced segments at confirmed boundaries or mark cost unknown. Also test end-before-final-stats delivery with queued B and a missing baseline after resume. Neither warrants a zero estimate.

### 6. Blueprints

**O9.** A blueprint grants `mcp__files__read` while the server also offers `delete`. The proposed mapping enables the server's tools. A launch restriction narrowing the server to `read` would likewise be ineffective. Reject individual-tool grants without enforceable filtering. Demonstrate isolation of other configured servers and non-search connectors before permitting those categories.

**O10.** Give a blueprint `[Read, Agent]` and have a child request a shell command. The observations establish child mode behavior only. They do not establish inheritance of `enabledTools`. Require a child-level refusal test, including resumed sessions, or reject restricted blueprints combining delegation with unavailable tools.

### 7. ON-036 regression disposition

The earlier design review O1, O7 and O8 recur in O1, O6 and O4 here. The code review O5–O7 warrant delayed child completion and cancellation fixtures. Accept the proposed serialized changes and clearing before completion, subject to an actual wire assertion that no queued start escapes a failed change, as in the earlier code review O1/O9.

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O1 | safety | Preserving an unconditional shell permission undermines mandatory cards. |
| codex-a/O2 | safety | Resume can execute before interruption or runtime verification. |
| codex-a/O3 | factual | Existing failed completion closes the supposedly reusable session. |
| codex-a/O4 | factual | Cancellation can precede callback registration and strand a card. |
| codex-a/O5 | safety | A parent interrupt conflict can leave children running. |
| codex-a/O6 | factual | Awaiting accounting RPCs inside notification dispatch blocks their replies. |
| codex-a/O7 | safety | Orphan snapshots miss descendants and can terminate unrelated work. |
| codex-a/O8 | factual | A single total delta cannot price mixed-model usage. |
| codex-a/O9 | safety | A single MCP tool grant expands to the server. |
| codex-a/O10 | safety | Restricted child tool inheritance is unestablished. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Vibe behavior used in the sequences | accepted | Pinned design, What was observed, especially Environment, Interrupt, Subagents, Resume and Usage. |
| O1–O2 authorization gaps | inference | Environment and Opening steps 3–5 against the reported observations and ON-037 approval 5. |
| O3 completion semantics | independent | `bridge/session.py:449–505@28bdd0f`. |
| O4 and O6 dispatch ordering | independent | `bridge/adapters/acp.py:158–215@28bdd0f`, `bridge/session.py:463–486@28bdd0f`. |
| O5 and O7 failure sequences | inference | Parent conflict and child independence in the design, plus the two process trees above. |
| O8 insufficient pricing information | inference | Usage and Settings changes sections, arithmetic above. |
| O9 grant expansion | independent | Pinned design, Blueprints, MCP mapping. |
| O10 child enforcement | not checked | Tool limits probes covered commands and files. Subagent observations cover modes. |
| ON-036 parallels | independent | Both released Codex stage 02 reviews at `28bdd0f`, objection IDs above. |
