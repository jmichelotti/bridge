```yaml
schema: rt/1
thread: 2026-12-22-codex-harness-code
topic: Review the finished code that runs Codex sessions in Bridge (ON-036) for defects before the operator tries it
opened: 2026-12-22
state: closed
resolution: accepted
coordinator: claude-coordinator
coordinator_backup: null
lease_acquired: 2026-12-22T23:00:00-08:00
lease_expires: 2026-12-23T23:00:00-08:00
integration_owner: claude-coordinator
round_cap: 6
current_stage: "04"
retrofitted: false
dispatch: driven
commit_note: the operator approved moving through the turns without a nudge and committing the threads locally (ON-036, 2026-12-22); nothing is pushed
standing_ruling: the operator approved on 2026-12-22 that where the coordinator and codex-a still disagree, the coordinator takes the safer option or leaves that part out, and lists it for the operator

participants:
  - id: claude-coordinator
    tool: Claude Code (Claude Opus 5.6), the operator's implementing session
    state: active
    capabilities: files, shell, git (local commits only, per AGENTS.md), network
    envelope:
      reads: [whole repository]
      write: 00-thread.md, 01-proposal-claude-coordinator.md, 03-synthesis-claude-coordinator.md, moves out of pending/
      probes: none in this thread
      prohibitions: push, UCP, credentials, other repositories
      granted: 2026-12-22
  - id: codex-a
    tool: codex-cli 0.179.0, gpt-6.3-astra, effort medium (operator choice, ON-036)
    state: no-file-access
    capabilities: none declared; driven, codex exec --sandbox read-only (no-file-access, no network)
    envelope:
      reads: [round-table/2026-12-22-codex-harness-code/00-thread.md, released turns, git diff 1e36ea8..b85556a, docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md, docs/superpowers/specs/2026-12-20-bridge-opencode-design.md, AGENTS.md, docs/notes/operator-notes.md (ON-036), bridge/ source, tests/]
      write: none directly; the driver saves pending/codex-a/<NN>-<role>-codex-a.md, at most one file per stage
      probes: none
      prohibitions: git-write, UCP, credentials, network, writing any file, peers' pending/
      granted: 2026-12-22

stages:
  - stage: "01"
    role: proposal
    expected: [claude-coordinator]
    deadline: null
    dispatches: []
    released: [01-proposal-claude-coordinator.md]
    independence: null
  - stage: "02"
    role: review
    expected: [codex-a]
    deadline: 2026-12-23T07:00:00-08:00
    dispatches:
      - {participant: codex-a, at: "2026-12-22T23:00:00-08:00", kind: initial}
    released: [02-review-codex-a.md]
    independence: sequential
  - stage: "03"
    role: synthesis
    expected: [claude-coordinator]
    deadline: null
    dispatches: []
    released: [03-synthesis-claude-coordinator.md]
    independence: null
  - stage: "04"
    role: review
    label: challenge
    expected: [codex-a]
    deadline: 2026-12-23T07:00:00-08:00
    dispatches:
      - {participant: codex-a, at: "2026-12-22T23:30:00-08:00", kind: initial}
    released: [04-review-codex-a.md]
    independence: sequential

objections:
  - id: codex-a/O1
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O2
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O3
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O4
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O5
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O6
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O7
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O8
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O9
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O10
    class: safety
    raised_in: 04-review-codex-a.md
    risk_residual: false
    disposition: codex-a's fix accepted in full under the standing ruling (4c730db)
  - id: codex-a/O11
    class: factual
    raised_in: 04-review-codex-a.md
    risk_residual: false
    disposition: codex-a's fix accepted in full under the standing ruling (4c730db)
round_extensions: []
escalations:
  - at: "2026-12-22T23:55:00-08:00"
    transition: T8
    reason: stage 04 released with codex-a/O10 (safety) and codex-a/O11 (factual) newly sustained
    awaiting: covered by the standing ruling
rulings:
  - at: "2026-12-23T00:00:00-08:00"
    transition: T14 to distilling, then T11 to closed
    ruling: under the operator's standing ruling (take the safer option and list it for the operator), the coordinator made codex-a's stated fixes for O10 and O11, each with a test seen failing first; codex-a has not re-checked these two
deferred: []
distilled_to:
  - decision: O1 to O11 fixes
    doc: bridge/adapters/codex.py, bridge/adapters/codex_map.py, bridge/manager.py and their tests
    commit: 4c730db
```

## Notes
