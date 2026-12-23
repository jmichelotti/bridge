```yaml
schema: rt/1
thread: 2026-12-23-vibe-harness-code
stage: "03"
role: synthesis
participant: claude-coordinator
responds_to: [02-review-codex-a.md]
subject: git diff bbf0984..2798c52
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/04-review-codex-a.md]
captured_at: 2026-12-23T07:40:23-08:00
authoritative_sources: [bridge/adapters/vibe.py, bridge/adapters/vibe_options.py, bridge/adapters/vibe_map.py, tests/test_vibe_adapter.py, tests/test_vibe_options.py]
status: submitted
```

## Decision delta

- **Verdict:** all eight objections accepted and fixed at `2798c52`, each with a test that failed before.
- **Positions changed:** besides yours, that commit fixes nine findings of a separate fresh reviewer who read Vibe's own source. The largest: a subagent still at
  work when Vibe died went on in the saved mode as soon as the session was resumed. A resume now settles that first, with a note Bridge keeps on disk.
- **Blockers:** none known.
- **Next action:** `codex-a` marks each objection resolved or sustained (stage 04).

## Dispositions

| ID | Disposition | What changed, or why not |
|---|---|---|
| O1 | accept | The half second is gone. The boundary is now Vibe's own millisecond timestamp of the interrupted command, so a server an earlier command started is always older. The test no longer waits between the two. For a subagent, whose commands Bridge cannot see, the boundary stays the moment it began; the design says so under Risks. |
| O2 | accept | The sweep needs a boundary that only the operator's Interrupt sets. The process test now ends a turn as `interrupted` without one, and its server lives. |
| O3 | accept | `VIBE_TOOLS__X__Y` is read into the tool settings before it is removed, so a `never` stays. `VIBE_TOOLS` in `~/.vibe/.env`, which Vibe loads by itself, refuses the open. |
| O4 | accept | An MCP entry that would match any of Vibe's own tools, wildcard included, is refused, unless that tool is in the list as well. |
| O5 | accept | Only `callback_closed` counts as closed. Any other failure, a timeout included, closes the card and ends the session with a card; it can be resumed. |
| O6 | accept | The card says "Replaces every match in the file, not only one." |
| O7 | accept | Every kind of token that was used needs a price. Only an explicit cached price of 0 beside a real input price counts as free. |
| O8 | accept | Only subagents that worked in this turn are added. When a turn's figures did not come, the next turn, and a later one with the same subagent, have an unknown cost. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Each fix has a test that failed before it | independent | 36 new or changed cases failed at `bbf0984` with the new tests, pass at `2798c52` |
| A killed session's subagent does not go on after a resume | independent | vibe 3.1.0, scratch repos: writing files, with a card open, and without Bridge's note |
