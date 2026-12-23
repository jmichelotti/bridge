---
schema: rt/1
thread: 2026-12-23-helpers-and-live-view-design
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md, 01-proposal-codex-a.md]
subject: docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md@439e17c
requests_response_from: []
expected_response_paths: []
independence: sequential
captured_at: 2026-12-23T12:42:08-08:00
authoritative_sources:
  - "docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md@439e17c"
  - "docs/notes/operator-notes.md@439e17c, ON-030, ON-035, ON-039"
  - "bridge/ and tests/ at 439e17c, line references below"
  - "mockups/2026-12-23-deck/ at 439e17c"
status: submitted
---

## Decision delta

- **Verdict:** Keep Bridge-owned sessions, the short tool call with asynchronous completion, and a shared visual feed. Revise permission, capability enforcement and delivery before planning implementation.
- **Positions changed:** O1 resolved by the overview camera. O2 remains open. Background lifecycle events improve visibility but cannot establish what a reviewer submitted.
- **Blockers:** O3–O7 affect even the first useful release. O8 blocks writable delegation.
- **Next action:** Specify one Claude-to-Vibe research hand-over end to end, including refusal, cancellation and recovery. Prove the restricted helper configuration before extending the matrix.

## Body

I did not inspect any pending/ directory other than my own.

I authored the Watch Floor proposal and both `watch-floor` mockups. My criticism of them is self-review. I independently inspected the pinned source and coordinator mockups. No probes, rendering or measurements were performed. The timestamp identifies the supplied review dispatch.

### A — follow the hand-over

The following changes are **inferences** from the independent source findings in the appendix.

1. Authenticate a live lead, resolve its exact target and reserve a call ID before doing anything asynchronous. Validate the requested capabilities and authorization. A Bridge-owned permission card needs its own answer destination and a hash covering the complete proposed delegation. Today's `Session.answer` forwards request answers to the harness.
2. After approval, recheck ownership, incarnation, mode, availability and capacity atomically. Register the child before awaiting its opening. Deliver a marked brief. Keep helper permission cards actionable in their original session, with a linked indication on the lead. A helper waiting on a message-answer card has not finished its assignment.
3. Capture terminal outcome after the helper settles, including failure and interruption. Resolve the race between inline answer and delayed delivery once per call. A transport disconnect leaves an uncertain delivery, never permission to start another helper.
4. Use a separate durable report inbox. Drain only after lead state, cards and operator queue settle. Operator messages win. Never answer either kind of card with a report. Batch simultaneous completions in recorded order. Retain undelivered reports on send failure. Never count a report as operator authorization or reset the autonomous-turn limit with it.
5. Interrupt freezes delivery and cancels children, including when the lead has already gone idle. Stop and shutdown revoke calls before awaiting cleanup. Reopening shows unresolved work as interrupted or delivery uncertain. Delete cancels descendants, invalidates callbacks and explicitly decides whether their histories remain. Never resurrect a deleted lead.

### Smallest useful A

**Inference, ON-039 lines 874–883.** Start with Claude asking GLM through Vibe to examine named files and return a concise opinion. Use a fresh restricted worker per call, one outstanding assignment per lead, a linked card, Stop, and at most one automatic return turn per operator message. No recursive delegation from that return. Include the late-report path immediately. Defer continued workers, standing instructions, writes, sidebar nesting, routing and model ranking. Add DeepSeek once its restrictions are demonstrated. A Claude tool invocation and resume remain unverified in the supplied observations.

**Inference, design lines 44–53.** Savings are plausible for substantial reading. A tiny question can cost more after tool descriptions, brief generation, cached context rereads, report ingestion and verification. Compare matched tasks with and without delegation. Measure Claude input, cache reads/writes, output, retries, verification turns, wall time, accepted result and helper usage separately. Include sessions where the tools are available but unused. Never equate list-price savings with plan-limit relief.

### B and C — combine the strongest parts

**Inference from the mockup review below.** Choose the coordinator's walkway, responsive folder grouping, crew gestures and retained exchange history. Borrow Watch Floor's explicit state words, stable plaques, persistent direction and inexpensive stationary geometry. Keep a compact exchange strip when the side history disappears. Preserve title and model together for duplicate models. Drop continuous decorative motion and the factory's permanently moving belts. My six-seat layout is too rigid for production, and its oversized plaques compete with the room. Keep the operator's rendered comparison decisive on appearance.

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O3 | safety | The operator's own hypothetical GLM example passes the quote check. A research grant also silently becomes an edit grant. Bind explicit intent to exact target, capability and scope, with visible revocation and a card for ambiguity. |
| codex-a/O4 | safety | Mode ranks cannot contain shell, configured integrations or hooks. A read-only worker can retain command tools. Require enforceable per-adapter capability profiles and refuse unsupported combinations. |
| codex-a/O5 | safety | A report sent normally can discard an operator message or answer a plan. Add the separate inbox and serialized dispatch rules above. |
| codex-a/O6 | safety | Late approval or startup can outlive Stop, deletion or restart. Persist call lifecycle and cancellation before awaiting work, then reject stale completions. |
| codex-a/O7 | safety | A matching tool name does not establish server identity. A lost reply can duplicate work. Authenticate the exact registered server and call, deduplicate retries, and disable unavailable delegation visibly. |
| codex-a/O8 | safety | One helper per folder still allows a lead and worker to overwrite each other. Require exclusive writable ownership or isolation before enabling writes. Label observed edits separately from verified changes. |
| codex-a/O2 | factual | Open. A successful driver exit can accompany a refused or incomplete review. Show command lifecycle only unless a structured reviewer outcome confirms the turn. |
| codex-a/O9 | factual | Ordinary handoffs already have parents. A parent-based feed can mislabel a fresh chat as a worker. Require an explicit relationship type and independently tracked outstanding tasks. |
| codex-a/O10 | factual | A healthy 12 fps calm view meets the proposed under-15 fallback condition. Measure missed target frames instead and recover immediately to 2D on context loss. |
| codex-a/O1 | preference | Resolved. The proposed overview preserves visibility. I still prefer a stationary full-quality camera. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Session and adapter limitations underlying O3–O9 | independent | Pinned source references in appendix. |
| Live harness behavior and rendering costs | accepted | Coordinator design lines 31–61. |
| Proposed remedies, sequencing and visual combination | inference | Failure cases above and operator requirements ON-039:863–883. |
| Real authorization miss rate, actual savings, render quality and restoration | not checked | No runtime probes or representative labelled samples authorized. |

## Evidence appendix

The line-level lifecycle and five-harness evidence exceed the review budget because the requested safety assessment depends on distinguishing what each adapter actually enforces.

### Authorization and lifecycle — independent source findings

All paths below are relative to the repository at `439e17c`.

- **O3.** `bridge/manager.py:367–370` sends blueprint starters through ordinary `send`. `bridge/gui/js/app.js:616–642,665–673` sends handoff text through the same operation. `bridge/session.py:513–527` logs `user_message` without provenance. A stored message alone cannot prove authorship. Preserve origin at intake. Explicitly distinguish operator-composed text from imported prompts, quoted examples and generated reports. The operator's actual investigation prompt at `docs/notes/operator-notes.md:841–854` is a useful negative test. Follow-ups such as “ask it again” lack names, while unsupported DeepSeek medium should produce an effort correction, not another permission question. There is no defensible frequency estimate. Classify real requests, negations, pasted examples and pronouns in a labelled corpus before claiming the rule is convenient. A composer indication showing the detected grant before Send offers a low-friction correction mechanism.
- **O5.** `bridge/server.py:387–410` dispatches ordinary sends, answers and interrupts. `bridge/requests.py:10–21` hashes selected payload fields. `bridge/session.py:565–584` consumes a card and forwards its answer. `session.py:449–475` calls the completion callback before interpreting outcome or draining queued input. `manager.py:231–232` currently uses that callback only for branch refresh. `session.py:533–563` rejects blocking requests, replaces the one queued message and closes message-answer cards as answered by the operator. `session.py:527–531` catches send errors internally. `bridge/adapters/codex.py:448–475` interprets a specific plan reply as authorization to implement. Add a post-settlement notification and a delivery result. Keep the operator queue completely separate. A helper receiving operator input needs an explicit assignment boundary or a deliberate takeover that ends reporting.
- **O6.** `manager.py:249–282` registers a session before opening it, with approval defaulting to auto. `session.py:285–325` publishes the opened adapter without a post-await cancellation check. `session.py:612–620,630–649,680–700` handles local interrupt, queued interruption and stop. `server.py:402–426,542–551` has no descendant coordination. `manager.py:373–412,553–600` resumes by incarnation, deletes individual trees, preserves ledger history and recovers stopped sessions. Revalidate after each await. Include direct child resume, mode changes, send-queued interruption, failed lead and concurrent shutdown in the cancellation tests. Persist delivery uncertainty before transmission so crash recovery cannot silently replay a potentially accepted report.
- **O7.** `bridge/adapter.py:41–52` has no server parameter. `bridge/server.py:1028–1035` already binds loopback. `bridge/adapters/codex_map.py:645–654` provides server and tool names, while `vibe_map.py:498–513` maps the presented effect. The design alternates between a key in the URL and a header. Use an opaque nonsecret route identifier and a separate ephemeral header credential. Bind it to incarnation, active turn and owned child IDs. Never log it. Authenticate before parsing expensive payloads, bound request size and concurrency, and refuse unknown methods. Automatically answer only a positively identified Bridge request. If identity is ambiguous, preserve the native card. Reject stale calls after server loss. Show availability after open and resume. The 50-second guarantee needs per-harness evidence, particularly Claude and agy. The existing observations do not establish it for every harness.

### Capability matrix — independent code, inferred limits

| Harness | What the pinned implementation establishes | Minimum consequence |
|---|---|---|
| Claude | `bridge/adapters/claude.py:827–881` separately supplies tools, permission mode, user/project/local settings and hooks. `claude_map.py:28–34` also lists Plan. | A built-in tool list alone does not prove isolation from configured hooks and integrations. Verify the effective restricted profile, including Plan leads. |
| Codex | `codex_options.py:18–24,154–209` distinguishes sandbox, reviewer and separate feature/MCP limits. Shell is mandatory. `codex.py:646–679` handles escalation requests. | Deny escalation for research, disable ancillary features and resolve Auto-review explicitly. Ask mode still has workspace-write sandbox. |
| opencode | `opencode_config.py:151–162,195–208,269–307` can leave configured shell rules in force and refuses conflicting plugins or agent rules only on the restricted path. | Plan alone cannot certify reads. Reuse restricted tool mapping, reject conflicts and verify the effective agent. |
| Vibe | `vibe_options.py:93–109,201–206,275–302,318–327` disables two file tools in read-only mode. Shell, connectors, MCP and agents have separate controls. `vibe.py:356–384` applies tool limits and workspace trust separately. The Vibe design line 105 records trusted hooks. | Start with explicit Read only, no shell, connectors, MCP or children. Grep and Glob require Bash in this mapping. Exclude uncontained hooks or refuse launch. |
| agy | `agy.py:418,530–550` enables app rules and filters tools out of ACP settings. `session.py:401–434` can automatically answer permissions. `rules.py:301–339` permits qualifying edits and commands. | Do not advertise rank-zero containment. Disable automatic grants for restricted workers and defer support until verified. |

**O8.** `bridge/adapters/codex_map.py:320–338` emits proposed diffs before approval. `claude_map.py:624–640` adds a diff only when available. Commands can change files without supplying a diff. A shared working tree also includes pre-existing operator edits. Record proposed, successful and unknown effects distinctly. `bridge/server.py:86–100` deliberately defers Codex accounting to its logs, so call costs may arrive late or remain unknown.

### Feed and pictures — independent inspection except my own mockups

- **O2/O9.** `bridge/gui/js/app.js:616–642` proves ordinary handoffs use parent IDs. `manager.py:436–454` exposes session state and parent. `session.py:269–283,449–475` distinguishes unseen completion imperfectly from other idle transitions. Derive Done from a normal completed turn, separate interrupted and newly opened idle, and prioritize actual pending cards. `claude_map.py:56–60,696–723` consumes task starts and terminal notifications without emitting lifecycle events. `claude.py:191–194,550–594` uses tracked work to defer turn completion. Keep background display state separate from whether the composer can send. `vibe_map.py:318–323,433–447` already distinguishes launched children from finished ones. Unknown task text and results must remain unknown. Snapshot plus ordered updates on re-entry prevents stale graphics after a hidden interval. A driver-generated structured outcome would support confirmed reviewer messages without exposing pending turns.
- **Coordinator mockups.** Under `mockups/2026-12-23-deck/`, `claude-deck-2d.html:25–48` groups actual relationships effectively but allocates no seat for a child whose lead is absent. `chrome.js:41,54,59–65` hides history below 1100 px, interpolates mock text as HTML and lacks explicit per-seat state words. Use text nodes for live data. `play.js:28–53` seeds a prior loop and delays messages until landing, so the opening history contains future scenario messages. Production history should follow observed timestamps regardless of animation. `claude-works-2d.html:82–90` gives pending work a memorable desk destination, but its crate count depends on scenario timing. Derive it exclusively from outstanding requests.
- **My mockups, self-review.** `watch-floor-2d.html:48–50,82–94` hard-codes folders and routes and lets inspection replace the latest message. `watch-floor-3d.html:110–113,124–143` preserves inexpensive geometry and labels but lacks a real fallback. Both need a common layout engine, an always-accessible inbox and separately selectable history.
- **O10.** Design lines 59–61 already exceed all four proposed personal-machine limits in lines 252–254. `claude-deck-3d.html:205–216,237` recreates the full composer on resize without explicit disposal and moves the full camera without checking reduced motion. `play.js:62–80` continues scheduling animation callbacks while hidden. Stop scheduling when the view closes or hides. `bridge/webview_guard.py:795–829` handles browser and renderer failure separately and does not rebuild a GPU-lost scene. Retain a DOM fallback immediately, rebuild from the current feed, and handle restoration that never arrives. Measure visible Remote Desktop CPU, RAM, repeated resize/reconnect and a second window before enabling enhanced rendering.
