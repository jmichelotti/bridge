```yaml
schema: rt/1
thread: 2026-12-22-codex-harness-code
stage: "04"
role: review
participant: codex-a
responds_to: [03-synthesis-claude-coordinator.md]
subject: git diff b85556a..7e60ef0 -- bridge tests
requests_response_from: []
expected_response_paths: []
independence: sequential
captured_at: 2026-12-22T21:41:00-08:00
authoritative_sources: [bridge/adapters/codex.py, bridge/adapters/codex_map.py, bridge/session.py, bridge/manager.py, bridge/gui/js/store.js, tests/test_codex_adapter.py, tests/test_codex_map.py, tests/test_server.py]
status: submitted
```

## Decision delta

- **Verdict:** All nine original objections are resolved. Two additional defects remain, including one safety blocker.
- **Positions changed:** I accept the nine fixes in 03-synthesis-claude-coordinator.md.
- **Blockers:** codex-a/O10 and O11.
- **Next action:** Clear interrupted plans and prevent duplicate card closures before the operator trial.

## Body

I authored none of the reviewed code or tests. I did not inspect any pending/ directory other than my own.

I inspected the pinned diff and traced the named tests against the previous implementation. Test outcomes below are counterfactual deductions. No tests or live probes were run.

## Objections

| ID | Class | Status | Reason and regression check |
|---|---|---|---|
| codex-a/O1 | safety | resolved | `codex.py:442` checks ownership and liveness under the lock. The previous implementation sends the forbidden start after confirmation times out in the named test. |
| codex-a/O2 | safety | resolved | `codex.py:360` guards every writing `_apply`. Previously the Plan test would observe a workspace-write update and second start. |
| codex-a/O3 | safety | resolved | `codex_map.py:159–162` preserves unquoted arguments. The added Windows path case loses backslashes under the previous parser. |
| codex-a/O4 | safety | resolved | `codex_map.py:605–618` appends execution context even with an existing reason. The previous mapper returns only `Why` for the added differing-directory and permission cases. |
| codex-a/O5 | factual | resolved | `codex.py:494` matches the child turn ID. Previously stale k1 completion releases `h.turn` before the asserted k2 text arrives. |
| codex-a/O6 | factual | resolved | `codex.py:496–499,617–618,699` expires child questions and captures the asking ID. Previously the test times out waiting for early closure. It exercises expiration, although it does not independently exercise the steering ID race. |
| codex-a/O7 | factual | resolved | `codex.py:538–545` closes outstanding RPC cards. Previously the test's second send encounters the blocking request. See O11 for a separate regression. |
| codex-a/O8 | factual | resolved | `manager.py:416–419` uses thread totals without an installed adapter. Previously the retained-session test lacks the asserted quota field. |
| codex-a/O9 | factual | resolved | `test_codex_adapter.py:956–959` lets stdin processing continue during delayed confirmation. Removing serialization now permits the logged start to precede confirmation. Reverting only the test change would still pass with correct production code. |
| codex-a/O10 | safety | sustained | An interrupted plan remains eligible for implementation after its card closes. |
| codex-a/O11 | factual | sustained | Normal completion can overwrite an operator's recorded permission decision with a lost-card event. |

### Additional findings

**O10 — safety.** In Plan mode with a ready sandbox, receive a completed plan item, then interrupt before normal turn completion. `codex.py:614` retains `_plan`. `session.py:477–485` closes the card as lost, while `codex.py:534–548` leaves the plan cached. A subsequent ordinary message containing `Approved.` triggers `codex.py:433,444–448`, restores the writing mode and substitutes `Implement the plan.` despite no open plan card. Clear `_plan` in `_finish` whenever `ended != "normal"`. The explicit recovery at lines 458–460 can still reopen a failed approval attempt. Test that the post-interrupt message remains literal and Plan stays active.

**O11 — factual.** Answer an RPC card with Deny while its turn's normal completion is already queued. `codex.py:691` resolves the future and `session.py:595–604` records the operator's decision. Before the request coroutine resumes its cleanup at `codex.py:651`, completion snapshots every request at line 538 and emits another closure as lost. `store.js:759–764` replaces the displayed decision with that last record. Filter `_requests` in the snapshot to entries whose answer future is still pending. Test by delivering completion immediately after `answer` without yielding to the request coroutine and assert a single denied closure.

The additional `grantRoot` test also distinguishes the previous mapper, which offered the folder request. The new refusal at `codex_map.py:620–621` is appropriate.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| O1–O9 implementation dispositions and folder refusal | independent | `git diff b85556a..7e60ef0 -- bridge tests` and cited lines at `7e60ef0`. |
| Named tests' ability to expose previous behavior | inference | Compared each assertion and stub execution order to its corresponding previous code path. |
| O10 and O11 consequences | inference | Concrete event orders and state transitions cited above at `7e60ef0`. |
| Actual red/green runs and live behavior | not checked | No probes authorized. |