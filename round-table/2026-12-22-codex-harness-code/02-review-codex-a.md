```yaml
schema: rt/1
thread: 2026-12-22-codex-harness-code
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md]
subject: git diff 1e36ea8..b85556a -- bridge tests
requests_response_from: []
expected_response_paths: []
independence: sequential
captured_at: 2026-12-22T21:37:08-08:00
authoritative_sources: [bridge/adapters/codex.py, bridge/adapters/codex_map.py, bridge/adapters/codex_options.py, bridge/session.py, bridge/manager.py, bridge/server.py, bridge/codex_usage.py, bridge/ledger.py, bridge/gui/js/cards.js, bridge/gui/js/composer.js, tests/test_codex_adapter.py, tests/test_codex_map.py, tests/test_server.py]
status: submitted
```

## Decision delta

- **Verdict:** Hold the operator trial until the safety defects are fixed.
- **Positions changed:** I challenge the readiness recommendation in 01-proposal-claude-coordinator.md.
- **Blockers:** codex-a/O1, O2, O3 and O4.
- **Next action:** Fix the safety paths and add deterministic regression tests before the trial.

## Body

I authored none of the reviewed changes. I did not inspect any pending/ directory other than my own.

All line references below are at `b85556a`. The sequences are static deductions from the cited code. No tests or live probes were run.

### 1. Turn ordering and races

**codex-a/O1 — safety.** In `codex.py:440–447`, a send waiting behind `set_option` can proceed after the change fails confirmation. Start a mode change, call `send` during the wait, then withhold confirmation. `_fail` marks the adapter dead and finishes the pending turn. `Session` schedules asynchronous close (`session.py:499–505`). Once the lock releases, `_start_turn` has no check that it still owns a live turn. It can issue `turn/start` before close runs. Recheck `_dead` and `self._turn is turn` immediately inside the lock, before any RPC.

**codex-a/O5 — factual.** In `codex.py:492`, child completion removes the thread regardless of its turn ID. Start child C/1, complete it, start C/2, complete the main turn, then receive another completion for C/1. Bridge finishes while C/2 runs and can dispatch queued work. Ignore child completions unless `_children.get(thread) == codex_id`.

**codex-a/O6 — factual.** `codex.py:673,684–688,701–704` determines the steering target when the spawned task runs. A child asks during C/1, finishes, then starts C/2 while the main turn remains active. Answering the still-open C/1 card sends the answer to C/2. Capture the asking turn ID from the notification in `_Question`, expire child questions on matching completion and never retry against a different turn.

**codex-a/O7 — factual.** `codex.py:530–536,713–719` cancels outstanding RPC requests on normal completion without closing their cards. Send an approval request, let its card open, then complete normally before withdrawal. `session.py:464–475` leaves the blocking request registered. The next send is refused and the adapter cannot answer it. Emit `request_closed` for each outstanding RPC before dropping it, including on normal completion.

### 2. Safety and permission replies

**codex-a/O2 — safety.** Open directly in Plan with readiness `notConfigured` and no blueprint restrictions. `codex.py:205,254` leaves `_before_plan` at `default`. Approving a plan at `443` calls `_apply` directly, skipping the readiness guard at `402`. Bridge requests `workspaceWrite` and will start implementation if confirmed. Enforce readiness for every write mode inside `_apply`, including plan restoration.

Independent inspection of `codex_map.py:640–673` found no Deny-to-Allow conversion or session-wide grant in the mapped replies. Extra permissions explicitly last one turn. Actual server enforcement was not checked.

### 3. Permission cards

**codex-a/O3 — safety.** `codex_map.py:153–157` accepts an unquoted third argument. With the quoted PowerShell executable from `tests/test_codex_map.py:34`, append ` -Command C:\work\run.ps1`. POSIX `shlex.split` consumes the backslashes and the card shows `C:workrun.ps1`. `cards.js:75` suppresses the raw command. Require the exact supported quoted wrapper and preserve the original whenever decoding is ambiguous. The simplest safe fix is to show the original command.

**codex-a/O4 — safety.** Send two command approvals with identical `command` and `reason` but different `cwd` and `additionalPermissions.fileSystem`. `codex_map.py:597–605` keeps the differences only in `raw`. `cards.js:75,239–261` displays identical cards. Render the working directory, network context and additional permissions alongside the command whenever present.

### 4. Usage

**codex-a/O8 — factual.** Import a priced Codex turn, retain the session, then restart without Codex installed. `manager.py:416–421,449` switches to Bridge session IDs and omits quota despite existing rows keyed by Codex thread. `composer.js:203–206` displays approximately $0.00. Use `thread_totals` for retained Codex sessions with a thread ID regardless of adapter availability. Update `tests/test_server.py:1670` to seed a priced row and assert its retained amount. I found no second recording path in `server.py:83–89` or duplicate import for unchanged keys in `ledger.py:253–265`.

### 5. Tests passing for the wrong reason

**codex-a/O9 — factual.** `tests/test_codex_adapter.py:888–902` sleeps inside the stub's synchronous stdin handler (`126–128`). Even if Bridge writes `turn/start` immediately, the stub cannot record it until after recording confirmation. The ordering assertion therefore passes without serialization. Schedule confirmation on a separate thread and keep reading stdin. Assert no start arrives before releasing confirmation, then exercise O1 with confirmation withheld.

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O1 | safety | A waiting start can survive failed mode confirmation. |
| codex-a/O2 | safety | Plan approval bypasses sandbox readiness. |
| codex-a/O3 | safety | Command shortening can remove path characters. |
| codex-a/O4 | safety | Cards conceal differing execution permissions and directories. |
| codex-a/O5 | factual | Stale child completion ends newer work. |
| codex-a/O6 | factual | A question can steer the wrong child turn. |
| codex-a/O7 | factual | Normal completion can leave an unanswerable blocking card. |
| codex-a/O8 | factual | Retained sessions can display zero despite imported usage. |
| codex-a/O9 | factual | The mode serialization test cannot observe premature writes. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| O1, O5–O7 message-order consequences | inference | Adapter and Session control flow cited above, including scheduling of close and steering tasks. |
| O2–O4 safety defects | independent | Mode guards, command parsing and card rendering at the cited lines. |
| O8 usage discrepancy | independent | Manager lookup, ledger keys and composer fallback cited above. |
| O9 false positive | independent | Stub reads and handles one message synchronously before reading the next. |
| Suite results and live Codex behavior | not checked | No probes authorized. Proposal evidence remains the coordinator's report. |