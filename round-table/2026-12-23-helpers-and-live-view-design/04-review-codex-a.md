---
schema: rt/1
thread: 2026-12-23-helpers-and-live-view-design
stage: "04"
role: review
participant: codex-a
responds_to: [03-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md@01ffeb3
requests_response_from: []
expected_response_paths: []
independence: sequential
captured_at: 2026-12-23T12:58:00-08:00
authoritative_sources:
  - "docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md@01ffeb3"
  - "docs/notes/operator-notes.md@01ffeb3, ON-039"
  - "bridge/ and tests/ at 01ffeb3, line references below"
status: submitted
---

## Decision delta

- **Verdict:** Revise before planning Ask. The synchronous return is a substantial improvement. Permission, reader containment, retry identity, web access and card ownership remain blockers.
- **Positions changed:** O2, O5, O6, O9 and O10 resolved. O3, O4, O7 and O8 sustained. O11 and O12 newly open.
- **Blockers:** O8 concerns the later Work step only.
- **Next action:** Take the proposed authorization boundary to the operator. Establish Claude's actual wait and cancellation behavior before selecting the timeout.

## Body

I did not inspect any pending/ directory other than my own.

I authored the earlier Watch Floor proposal and mockups. The combined scene incorporates those ideas. I did not independently evaluate their appearance. I inspected source and draft 2 at HEAD without executing tests or probes.

### Eight decisions for the first-step plan, in order

These are **inferences** from the evidence below.

1. **Authorization.** Recognize an affirmative delegation instruction in the dispatched operator message. Require an unambiguous target. Persist an explicit session grant separately. Quoted, imported, conditional or ambiguous text requires a card. A queued message cannot authorize work before dispatch.
2. **Reader boundary.** Start fresh, pin model and capabilities, refuse changes, validate effective settings before sending the brief. Disable web access initially. Refuse configurations whose restrictions cannot be established.
3. **Card ownership.** Give Bridge requests their own resolver, namespace and hash of the complete delegation. Deny or expire outstanding approval when its originating call ends. Preserve Interrupt while awaiting approval.
4. **Call identity.** Reserve one assignment per lead atomically, including pending approval and startup. Return its stable ID with every pending response. Repeated requests rediscover the same outcome. Refuse another assignment until the first settles.
5. **Waiting.** A single deadline includes approval and startup. Measure Claude's effective timeout with progress, disconnect and cancellation. Permit one additional bounded wait per assignment per operator turn. Then return pending and leave the card available.
6. **Queue and cancellation.** Keep the underlying turn working while fetching. A normal finish drains operator input first. Ordinary Interrupt preserves it. Send now cancels helpers before interrupting and dispatching the queued input. Close all outstanding waiters exactly once.
7. **Compaction and recovery.** Store assignments and grants outside model context. Allow `helper_result` to recover the sole recent assignment without remembering its ID. Preserve through compaction, reset authorization on `/clear`, and keep historical results available from their cards.
8. **Completion.** Report only final top-level assistant text for this assignment. Mark missing text, truncation, failure and interruption explicitly. Keep helper transcripts inspectable. Defer writing into an active helper and taking it over.

**Cut** automatic web access. **Keep** DeepSeek's folder search if its restricted profile passes validation. A reader limited to already-known filenames pushes discovery back onto Claude and undermines the daily-use case.

## Objections

### Sustained — replacement wording

**codex-a/O3 · safety.** Draft lines 147–148 say “A pasted text that names a model lets the lead ask that model a question.” ON-039:866 requires an explicit request. “GLM 5.3 through Vibe is the broken combination. Investigate locally.” grants permission. “Ask GLM 5.3 only after I approve the budget” grants it prematurely. Conversely, “Without changing anything, ask GLM 5.3 through Vibe to review this” triggers the negative-word rule.

**Replace with:** “A model mention never grants permission. Recognize an affirmative, unconditional instruction to delegate to the resolved target, respecting the scope of negation and quoted material. Otherwise ask once. Only an explicit chat-wide instruction or card grant persists. A later refusal or revocation wins.”

**codex-a/O4 · safety.** Lines 162–165 say “These are the tool limits blueprints already use, so nothing new has to be enforced.” A finite deny list leaves unknown tools unaccounted for. Trusted workspace hooks can execute separately.

**Replace with:** “Validate the effective reader capabilities and permitted folder before dispatch. Reject unknown executable extensions, uncontrolled workspace hooks, unverified tool exposure and incompatible settings. Freeze the worker's options. A reader never receives approval to expand its capabilities. Unsupported configurations cannot launch.”

**codex-a/O7 · safety.** Line 191 says “The same question to the same model, asked again while the first is running, joins it.” A lost response after completion still starts another paid call.

**Replace with:** “Bind an assignment to its lead, incarnation and originating turn. Atomically reserve its identity before approval. Retain completed outcomes for retries, including after disconnection. Refuse cross-lead retrieval and require a distinct intentional request for another run. Disable automatic tool approval whenever server identity or connectivity becomes uncertain.”

**codex-a/O8 · safety.** Lines 178–180 promise “One writer per folder” while permitting commands and other chats to edit. Line 208 relies on `git status` before and after. A pre-existing modified file can change again without changing status.

**Replace with:** “Writable delegation requires an isolated workspace or demonstrated exclusion of all competing Bridge writers, including commands and already-running work. Until then it is unavailable. Report observed operations and unattributed differences separately. Never infer authorship from status snapshots.”

### New and resolved

| ID | Class | Disposition |
|---|---|---|
| codex-a/O11 | safety | Open. Lines 163–164 automatically approve searches although queries can contain private file content and Vibe search can open pages. Remove automatic approval. Separate local reading from explicitly authorized web research on both harnesses. |
| codex-a/O12 | safety | Open. A Bridge approval can be consumed without resolving its MCP waiter, or survive a normal lead finish. Add an owned resolver, expiry, cancellation and queue ordering as specified above. |
| codex-a/O1 | preference | Resolved previously, retained at line 334. |
| codex-a/O2 | factual | Resolved by lines 287–290. |
| codex-a/O5 | safety | Resolved by lines 187–200. |
| codex-a/O6 | safety | Resolved by lines 223–235. |
| codex-a/O9 | factual | Resolved by lines 239, 261–293. |
| codex-a/O10 | factual | Resolved by lines 335–339. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Authorization counterexamples and replacement rules | inference | Draft 128–148, operator ON-039:866. No measured false-positive or false-negative rate. |
| Reader and card implementation limitations | independent | Source inspection detailed below. |
| Previous design remedies close O2, O5, O6, O9 and O10 | accepted | Draft lines cited in dispositions, conditional on implementation as written. |
| Claude timeout, automatic compaction during MCP, actual tool containment and hook refusal | not checked | No runtime probes. Draft 39–58 reports single-turn trials on restricted readers and no Claude model call. |

## Evidence appendix

The following line-level evidence exceeds the response budget because the requested adapter and waiting-path checks determine whether the proposed safeguards actually exist.

### Readers and web access

- **Independent.** `bridge/adapters/opencode_config.py:36–39,165–196,267–293` denies enumerated tool keys and known MCP server patterns. It rejects configured plugins and conflicting agent rules. `tests/test_opencode_config.py:176–184` checks that enumeration. This establishes no default denial for a newly introduced key. `bridge/adapters/opencode.py:435–465,565–589` reads configuration before launching and applies picker choices without verifying the effective tool inventory afterward. **Inference:** require a supported-version capability contract or stronger containment. An actual unknown tool running was not observed.
- **Independent.** `bridge/adapters/vibe_options.py:93–108,176–206,274–302` maps WebSearch to `web_search` and `connector_web_search_*`, requires WebFetch alongside it, and leaves connectors enabled for that combination. The code explicitly says search opens pages. `vibe.py:492–520` excludes connectors from the MCP conflict check and validates mode/model/effort without checking the resulting tool inventory. `vibe_map.py:249–274,498–525` normalizes tool effects, including fallback names. Never decide automatic approval from that display name. A typed search effect still carries an arbitrary query.
- **Independent.** `vibe_options.py:392–413` deals with currently untrusted workspaces. `tests/test_vibe_options.py:231–236` identifies the hook risk in a trusted folder. `vibe.py:535–594` permits runtime option changes and follows certain model changes. A helper-specific lock and a refusal on provider/model drift are needed.
- **Independent.** `bridge/adapters/claude.py:90–91,880` registers a no-op hook. It demonstrates a callback location. It supplies no evidence that a hook can exclude concurrent shell writes or other sessions.

### Waiting, cards and operator input

- **Independent.** `bridge/session.py:436–438,565–610` marks a request blocking and, on answer, consumes it and calls the adapter. `bridge/adapters/claude.py:351–370,686–690` resolves only futures Claude registered. An unknown ID silently does nothing. `bridge/requests.py:10–21` hashes selected fields. A Bridge-owned payload must be covered explicitly. `bridge/gui/js/composer.js:1102–1139` offers Interrupt only in `working`, so a blocking card changes that control to Send.
- **Independent.** `session.py:449–485,533–546,630–649` drains queued input on normal completion without checking outstanding request-answer cards, rejects sends while blocked, and implements Send now via a direct adapter interrupt. `tests/test_session.py:191,229,655,730` documents the distinct paths. Cancelling only through `Session.interrupt` misses Send now. Preserve the existing single operator queue and place no synthetic report in it.
- **Independent.** `claude.py:647–653` recognizes explicit `/compact` and `/clear`. `claude_map.py:64–70,976–993` ignores automatic compact boundaries and marks explicit history changes on normal completion. **Inference:** a manual compact queued during a working turn waits for settlement. No evidence establishes what Claude retains across automatic compaction during a tool call. Maintain recoverable call IDs outside its context. Three simultaneous readers and repeated `helper_result` requests can consume unbounded sequential time despite the eight-call concurrency cap. The statement at draft lines 100–101 that loops cannot happen yet should be narrowed to report-triggered loops.
