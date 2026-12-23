```yaml
schema: rt/1
thread: 2026-12-22-codex-harness-code
stage: "01"
role: proposal
participant: claude-coordinator
responds_to: []
subject: git diff 1e36ea8..b85556a
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/02-review-codex-a.md]
captured_at: 2026-12-22T23:00:00-08:00
authoritative_sources: [bridge/adapters/codex.py, bridge/adapters/codex_map.py, bridge/adapters/codex_options.py, tests/test_codex_adapter.py, tests/test_codex_map.py]
status: submitted
```

## Decision delta

- **Verdict:** I propose the code at `b85556a` as ready for the operator to try, once defects you find are fixed.
- **Positions changed since the design thread:** questions Codex asks in passing are answered into the
  running turn with `turn/steer`, because live Codex slept up to 12 hours waiting for the answer.
- **Blockers:** none known.
- **Next action:** `codex-a` reviews (stage 02).

## Body

I wrote all of this code and its tests. Please look hardest at:

1. **`codex.py`, order and races.** `send`, `_start_turn`, `_on_turn`, `_finish`, `interrupt`, `_expect_end`,
   `_steer`, `_apply` and `_fail` share `_turn`, `_children`, `_requests`, `_questions` and `_change_lock`. Is
   there an order of messages that leaves a session stuck, ends the wrong turn, or answers a request twice?
2. **Safety.** Is there any path where a turn runs before the mode is confirmed, where an operator's Deny is
   not sent as one, or where a reply could give a standing permission?
3. **What a card shows.** `unwrap_command` shortens the command on a permission card. Can it ever hide part of
   what will run?
4. **Usage.** `parse_log`, `thread_totals`, `on_turn` and the import loop.
5. **Tests that pass for the wrong reason.**

Report only defects you can explain with a concrete sequence or input. Skip style.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Whole suite passes at `b85556a` | independent | 741 tests, two known hangs deselected |
| Live behaviour matches the design's tables | independent | scratch repos, codex-cli 0.179.0, gpt-6-luna and gpt-6.3-astra |
| `config.toml` and `rules/` unchanged by all live runs | independent | file hashes before and after |
