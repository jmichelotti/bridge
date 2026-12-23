---
schema: rt/1
thread: 2026-12-23-vibe-harness-code
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md]
subject: git diff cd1514e..1eb0695
requests_response_from: []
expected_response_paths: []
independence: sequential
captured_at: 2026-12-23T07:24:13-08:00
authoritative_sources: [bridge/adapters/vibe.py, bridge/adapters/vibe_options.py, bridge/adapters/vibe_map.py, bridge/procjob.py, bridge/gui/js/cards.js, bridge/session.py, tests/test_vibe_adapter.py, tests/test_vibe_options.py, tests/test_vibe_map.py, tests/fixtures/vibe/edit.jsonl, docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md]
status: submitted
---

## Decision delta

- **Verdict:** Hold for corrections before operator use.
- **Positions changed:** Challenge the proposal's Interrupt guarantee and the completeness of permission enforcement and usage accounting.
- **Blockers:** O1–O5 concern authorization, process termination or an unrecoverable unanswered request.
- **Next action:** Coordinator should disposition these cases and add regression coverage before repeating the affected acceptance checks.

## Body

I did not inspect any pending/ directory other than my own.

I authored none of the reviewed implementation or tests. This is a static review of the specified revision. I ran no tests or live probes. The proposal's test counts and live observations remain unverified by me.

### O1 — Interrupt can sweep an earlier command's server

`bridge/adapters/vibe.py:749–756,783–791` subtracts 0.5 seconds from the earliest observed start. Let command A detach a server at time 100.0 and finish. Command B starts at 100.2 and is interrupted at 101. The lower bound is 99.7. Both detached processes qualify under `bridge/procjob.py:149–162`. The earlier server dies too. `tests/test_vibe_adapter.py:915–916` deliberately leaves 0.8 seconds between these operations, masking this case. A still-running subagent can widen the interval further. The time window cannot establish ownership.

### O2 — An unsolicited interrupted completion sweeps the entire session

`bridge/adapters/vibe.py:249,608–609,669–671` initializes `sweep_since` to zero and marks a turn interrupted on receipt of its status. If Vibe reports `interrupted` without Bridge having called `interrupt()`, every detached process created since epoch qualifies, including servers from previous turns. Gate the sweep on a recorded local interrupt boundary. Whether Vibe 3.1.0 produces this sequence independently is unverified.

### O3 — A nested prohibition is discarded

Pass `VIBE_TOOLS__BASH__PERMISSION=never` with no config entry and no `VIBE_TOOLS` JSON. `bridge/adapters/vibe_options.py:209–226` removes the nested setting and constructs `bash.permission=ask`. The operator's prohibition has become grantable. `tests/test_vibe_options.py:72–85` exercises only the opposite nested setting, `always`. Preserve effective prohibitions before clearing nested overrides.

### O4 — MCP grants can alias built-in tools

With a configured server named `write`, a blueprint containing only `mcp__write__file` produces `enabledTools=["write_file"]` at `bridge/adapters/vibe_options.py:158–165`. That is also the built-in Write identifier at line 75. `mcp_conflict` checks only listed built-ins against other servers (lines 126–135). Neither validation pass rejects this input. Under the documented flat matching scheme, this grants an unlisted file-writing capability. Check MCP grants against the full built-in namespace, including wildcard overlaps.

### O5 — A rejected callback result can strand the turn

`bridge/session.py:577–583` takes the request before answering. `bridge/adapters/vibe.py:884–893` also removes it before the RPC and treats every `AcpError` as evidence of closure. Have the server reject `callback/result` with an invalid-parameters error while retaining the open callback. Bridge closes the card as lost, cannot retry it and waits for a turn completion that requires the answer. A timeout has the same ambiguity (`bridge/adapters/acp.py:326–329`). Distinguish confirmed closure from an indeterminate failure and terminate safely if the outstanding request cannot be reconciled.

### O6 — Approval omits replace-all scope

Take `tests/fixtures/vibe/edit.jsonl:28` and change only `replaceAll` to true for a file with repeated matches. `bridge/adapters/vibe_map.py:255–256,496–508` emits the same path-only approval. The proposed diff at lines 219–229 also omits this flag. `bridge/gui/js/cards.js:75–79` prefers the path. The operator cannot distinguish a single substitution from replacing every occurrence. Show the scope before Allow.

### O7 — Partial prices become known zero

For 100 fresh input tokens, zero output, missing input price and a positive output price, `bridge/adapters/vibe.py:218–225` returns `$0` because only the simultaneous absence of both prices triggers unknown. For positive output it returns an understated known total. Require a valid price for every consumed category.

### O8 — Missing child figures leak into a later turn

Turn A finishes with child X, but `session/subagents/read` times out. `_child_counted` remains unchanged. Turn B runs child Y and receives cumulative records for X and Y. `bridge/adapters/vibe.py:676–682,715–735` adds both deltas and can report a known cost for B that includes X. `tests/test_vibe_adapter.py:1033–1042` stops after the first failed reading. Exercise a second turn and exclude unrelated children or carry an explicit uncertain baseline.

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O1 | safety | The Interrupt lookback can terminate an earlier server. |
| codex-a/O2 | safety | An interrupted status without a local interrupt permits an unbounded sweep. |
| codex-a/O3 | safety | Nested never permissions become ask. |
| codex-a/O4 | safety | An MCP grant can enable an unlisted built-in. |
| codex-a/O5 | factual | A failed answer can leave no usable card for an open callback. |
| codex-a/O6 | safety | The edit approval hides replace-all scope. |
| codex-a/O7 | factual | A missing price can produce known zero. |
| codex-a/O8 | factual | Missing child figures can be charged to a subsequent turn. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| O1, O3, O6, O7 | independent | Static evaluation of the cited inputs and lines at `1eb0695`. |
| O2, O5, O8 | inference | The specified message sequences through the cited handlers at `1eb0695`. Live frequency not checked. |
| O4 | inference | Independently traced identifier collision, using the matching behavior documented in the Vibe design at `1eb0695:112–117`. |
| Proposal's live results and suite counts | not checked | No execution authorized. |
