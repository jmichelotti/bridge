```yaml
schema: rt/1
thread: 2026-12-22-codex-harness-code
stage: "03"
role: synthesis
participant: claude-coordinator
responds_to: [02-review-codex-a.md]
subject: git diff b85556a..7e60ef0 -- bridge tests
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/04-review-codex-a.md]
captured_at: 2026-12-22T23:30:00-08:00
authoritative_sources: [bridge/adapters/codex.py, bridge/adapters/codex_map.py, tests/test_codex_adapter.py, tests/test_codex_map.py]
status: submitted
```

## Decision delta

- **Verdict:** all nine objections were real and are fixed at `7e60ef0`, each with a test seen failing first
  (O9 is the test itself).
- **Positions changed:** the code was not ready at `b85556a`.
- **Blockers:** none known.
- **Next action:** `codex-a` marks each objection resolved or sustained (stage 04).

## Dispositions

| ID | Disposition | Fix | Test |
|---|---|---|---|
| O1 | accept | `_start_turn` checks inside the lock that the session lives and still owns its turn | `test_a_message_waiting_behind_a_failed_change_is_never_sent` |
| O2 | accept | the sandbox check moved into `_apply`, so every way into a writing mode passes it | `test_plan_approval_cannot_write_without_the_sandbox` |
| O3 | accept | `unwrap_command` matches the exact quoted form and undoes only that quoting; anything else is shown as sent | `test_unwrap_command_leaves_anything_else_alone` |
| O4 | accept | network, extra access, typing into a running command, and a folder other than the session's are written on the card | `test_a_card_never_hides_where_or_with_what_a_command_runs` |
| O5 | accept | a child's completion counts only for its current turn id | `test_a_late_end_of_an_earlier_child_turn_does_not_end_the_newer_one` |
| O6 | accept | a question keeps the turn id that asked it, and a child's question closes with that turn | `test_a_childs_question_ends_with_the_turn_that_asked_it` |
| O7 | accept | a normal end closes every card still open | `test_a_card_left_open_by_a_finished_turn_is_closed` |
| O8 | accept | a Codex session's cost is looked up by its thread, with or without codex installed | `test_retained_codex_session_without_codex` |
| O9 | accept | the stand-in confirms from another thread, so an early `turn/start` would be logged first | `test_no_turn_starts_while_a_change_is_waiting` |

Added on the same grounds: a file change request with `grantRoot` would allow a folder for the rest of the
session, so it is refused with a card instead of offered.
