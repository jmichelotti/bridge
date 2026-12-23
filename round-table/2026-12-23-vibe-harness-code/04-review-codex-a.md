---
schema: rt/1
thread: 2026-12-23-vibe-harness-code
stage: "04"
role: review
participant: codex-a
responds_to: [03-synthesis-claude-coordinator.md]
subject: git diff bbf0984..2798c52
requests_response_from: []
expected_response_paths: []
independence: sequential
captured_at: 2026-12-23T07:41:04-08:00
authoritative_sources: [bridge/adapters/vibe.py, bridge/adapters/vibe_map.py, bridge/adapters/vibe_options.py, tests/test_vibe_adapter.py, tests/test_vibe_options.py, tests/fixtures/vibe/late_child.jsonl, docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md]
status: submitted
---

## Decision delta

- **Verdict:** Six resolved, two sustained. Four new objections.
- **Positions changed:** O1, O2, O4–O7 resolved against `2798c52`.
- **Blockers:** O3, O8 and the new recovery, mode and approval defects below.
- **Next action:** Coordinator should correct the remaining cases or record the safer disposition for the operator.

## Body

I did not inspect any pending/ directory other than my own.

I authored none of the implementation or tests. I independently read the committed diff and relevant source. No tests or live probes were run. The coordinator's live observations are accepted as reported, without independent verification.

## Objections

| ID | Class | Disposition and evidence at `2798c52` |
|---|---|---|
| codex-a/O1 | safety | **Resolved** for the reported half-second overlap. `vibe.py:851–854,909–913` removes the lookback and uses the command timestamp. The separately documented subagent limitation remains. |
| codex-a/O2 | safety | **Resolved.** `vibe.py:264,759–761` requires a locally established boundary. |
| codex-a/O3 | safety | **Sustained.** `vibe_options.py:232–250,266–271` still loses an explicit prohibition when environment representations overlap. See below. |
| codex-a/O4 | safety | **Resolved.** `vibe_options.py:146–155` checks exact and wildcard grants against unlisted built-ins, including `write_file`. |
| codex-a/O5 | factual | **Resolved.** `vibe.py:990–997` treats only `callback_closed` as confirmed closure and fails the session otherwise. |
| codex-a/O6 | safety | **Resolved.** `vibe_map.py:513–515` covers both direct and grouped replace-all edits. |
| codex-a/O7 | factual | **Resolved** for the reported absent fresh-input or output price. `vibe.py:230–237` requires each consumed category's effective price. |
| codex-a/O8 | factual | **Sustained.** `vibe.py:807–826` handles an RPC failure but misses an incomplete successful reply. |
| codex-a/O9 | safety | **Open.** Early work can continue during setup after Bridge observes it. |
| codex-a/O10 | safety | **Open.** `_follow` discards mode changes during `turn/start`. |
| codex-a/O11 | factual | **Open.** An unrelated tool's scalar `changes` argument can strand an approval. |
| codex-a/O12 | safety | **Open.** A reused child's creation timestamp can sweep servers from earlier turns. |

### O3 — Conflicting environment settings

Supply `VIBE_TOOLS__BASH__PERMISSION=never` followed in mapping order by `VIBE_TOOLS__BASH={"permission":"always"}`. The second assignment overwrites `never`, and Bridge emits `ask`. Reversing insertion order emits `never`. Likewise a nested `always` overwrites a `never` in the root JSON. The revised design at line 157 promises preservation wherever set. Smallest fix is to collect explicit prohibitions independently before merging and reapply them last, or refuse conflicting settings. Test both orders.

### O8 — Missing child in a successful reply

A uses X. Its successful `session/subagents/read` returns `subagents: []`. A's dollars are unknown at line 826, but X never enters `_children_missed`. B uses X again and receives X's cumulative $0.70, including A's $0.50. Lines 812–816 add $0.70 to B with a known price. Smallest fix is to add `turn.children - figures.children.keys()` to `_children_missed` on successful reads too. Avoid attributing the uncertain cumulative token delta to B. Similarly, missing runtime totals at lines 803–807 should retain uncertainty until a usable baseline returns.

### O9 — Detection does not stop early work immediately

Use `tests/test_vibe_adapter.py:494–508` with `TELLS=False`, a running-child notification after 0.05 seconds and `session/agent/update` delayed 0.6 seconds instead of 0.15. The stand-in acts after 0.3 seconds. `vibe.py:895–899` only sets `_early`; termination waits until lines 370–386 after multiple RPCs. A missing disk note is possible because lines 410–422 log and continue on write failure. The design at lines 101–103 records saved-mode child writes. End the job and record the note immediately upon the early notification. Prefer settling every resume when reliable prior completion cannot be established.

### O10 — A lock is mistaken for a checked settings reply

While `vibe.py:622–629` awaits `turn/start`, send `runtime/updated` with `activeAgent.name=bridge-accept-edits` during Ask and bypass false. Lines 570–571 discard it. The start reply checks only the turn ID at lines 618–619. Work can continue in the changed mode until the final figures arrive. Distinguish a pending settings RPC from a locked turn start and check mode during the latter.

### O11 — Arbitrary approval arguments

An MCP approval with `effect.kind="tool"`, `input={"changes":3}` reaches `vibe_map.py:513–515`. Unpacking the integer raises `TypeError`. `vibe.py:932–934,946–951` has already accepted the callback but never registers the card or replies. Restrict replace-all inspection to file edits and list-valued changes.

### O12 — Child lifetime differs from current work

Child X created at 100 goes idle. A subsequent command detaches a server at 150. X starts another turn at 200 with its original `createdAt=100`. Interrupt at 201 sweeps the server under `vibe.py:718,851–854`. The fixture `late_child.jsonl:27` distinguishes creation, update and active-turn identity. Use the current running transition's timestamp for a returning child. This exceeds the documented risk of processes started while the child was working.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| O1–O8 dispositions, O11 | independent | Static control flow and concrete inputs at the cited lines in `2798c52`. |
| O9 | independent | Stand-in timing at `tests/test_vibe_adapter.py:40,166–172,506` and setup ordering above. |
| Saved-mode writes | accepted | Vibe design lines 101–103 and stage 03 live report. |
| O10, O12 | inference | Specified notification orders through the cited code. Actual occurrence on 3.1.0 not checked. |
| Regression suite results | not checked | Execution outside this invocation's authority. |
