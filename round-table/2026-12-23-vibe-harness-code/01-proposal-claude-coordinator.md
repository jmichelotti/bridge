```yaml
schema: rt/1
thread: 2026-12-23-vibe-harness-code
stage: "01"
role: proposal
participant: claude-coordinator
responds_to: []
subject: git diff cd1514e..1eb0695
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/02-review-codex-a.md]
captured_at: 2026-12-23T07:23:10-08:00
authoritative_sources: [bridge/adapters/vibe.py, bridge/adapters/vibe_map.py, bridge/adapters/vibe_options.py, bridge/procjob.py, bridge/vibe_limits.py, tests/test_vibe_adapter.py]
status: submitted
```

## Decision delta

- **Verdict:** I propose the code at `1eb0695` as ready for the operator to try, once defects you find are fixed.
- **Positions changed since the design thread:** O7's rule for what Interrupt ends. The first version compared with the strays there
  were when Interrupt was pressed. Live, that missed the interrupted command itself, because Git Bash cuts the link to a program's parent while
  it runs. Now everything cut off that was created since the interrupted command (or subagent) began is ended.
- **Blockers:** none known.
- **Next action:** `codex-a` reviews (stage 02).

## Body

I wrote all of this code and its tests. The design is `docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md`. Please look hardest at:

1. **`vibe.py`, order and races.** `send`, `_start_turn`, `_compact`, `_on_turn`, `_on_child`, `_maybe_end`, `_end_turn`, `_finish`, `interrupt`, `_on_callback`,
   `_withdraw`, `answer`, `set_option`, `_fail` and `close` share `_turn`, `_running`, `_requests`, `_closed_callbacks` and two locks. Is there an order of messages that
   leaves a session or a card stuck, ends the wrong turn, or answers a request twice?
2. **Safety.** Is there a path where a turn runs before the mode is confirmed, where an unfinished turn goes on with tools after a resume, where a Deny is not sent as
   one, where a reply could give a lasting permission, or where a tool runs without a card that the design says must ask? Look at `session_env`, `_runs_ssh`, `tool_limits`,
   `mcp_conflict`, `write_mode_files` and `may_trust`.
3. **Processes.** `procjob.py`, `VibeClient`, and what `_end_strays` can end by mistake or miss.
4. **What a card shows.** Can `callback_event` leave out something that changes what an Allow means?
5. **Usage.** `_usage`, `_figures`, `VibeLimits`, and the server's plan figures. Can a turn be counted twice or not at all, or an unknown cost be shown as a known one?
6. **Tests that pass for the wrong reason.**

Report only defects you can explain with a concrete sequence or input. Skip style.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Whole suite passes at `1eb0695` | independent | 944 tests, two known hangs deselected; 12 window tests |
| Live behaviour matches the design's acceptance table | independent | scratch repos, vibe 3.1.0, glm-5-3 and mistral-medium-3.5 |
| `config.toml` and `trusted_folders.toml` unchanged by all live runs | independent | file comparison before and after |
