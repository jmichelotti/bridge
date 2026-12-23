```yaml
schema: rt/1
thread: 2026-12-23-helpers-and-live-view-design
topic: Pressure-test the design for models calling each other as helpers in Bridge and for the live view of it, 2D and 3D (ON-039), before anything is built
opened: 2026-12-23
state: closed
resolution: accepted
coordinator: claude-coordinator
coordinator_backup: null
lease_acquired: 2026-12-23T12:19:18-08:00
lease_expires: 2026-12-24T12:19:18-08:00
integration_owner: claude-coordinator
round_cap: 6
current_stage: "06"
retrofitted: false
dispatch: driven
commit_note: the operator told this session to commit only its own files and not to switch branches (ON-039, 2026-12-23); nothing is pushed
review_limit: at most three review rounds (stages 02, 04 and 06), then the open points go to the operator, who makes the final decisions (ON-039)

participants:
  - id: claude-coordinator
    tool: Claude Code (Claude Opus 5.6), the operator's design session
    state: active
    capabilities: files, shell, git (local commits only, per AGENTS.md), network
    envelope:
      reads: [whole repository]
      write: 00-thread.md, 01-proposal-claude-coordinator.md, 03-synthesis-claude-coordinator.md, 05-synthesis-claude-coordinator.md, moves out of pending/
      probes: none in this thread
      prohibitions: push, UCP, credentials, other repositories
      granted: 2026-12-23
  - id: codex-a
    tool: codex-cli, gpt-6.3-astra, effort high (operator choice, passed on every round)
    state: no-file-access
    capabilities: none declared; driven, codex exec --sandbox read-only (no-file-access, no network)
    envelope:
      reads: [round-table/2026-12-23-helpers-and-live-view-design/00-thread.md, released turns, AGENTS.md, docs/notes/operator-notes.md, docs/superpowers/specs/, bridge/ source, tests/]
      write: none directly; the driver saves pending/codex-a/<NN>-<role>-codex-a.md, at most one file per stage
      probes: none
      prohibitions: git-write, UCP, credentials, network, writing any file, peers' pending/
      granted: 2026-12-23

stages:
  - stage: "01"
    role: proposal
    label: codex-a proposes the visual parts B and C on its own; claude-coordinator proposes the full design
    expected: [codex-a, claude-coordinator]
    deadline: 2026-12-24T12:19:18-08:00
    dispatches:
      - {participant: codex-a, at: "2026-12-23T12:19:18-08:00", kind: initial}
    released: [01-proposal-codex-a.md, 01-proposal-claude-coordinator.md]
    independence: procedurally-independent
  - stage: "02"
    role: review
    label: review round 1, the full design
    expected: [codex-a]
    deadline: null
    dispatches:
      - {participant: codex-a, at: "2026-12-23T12:42:08-08:00", kind: initial}
    released: [02-review-codex-a.md]
    independence: sequential
  - stage: "03"
    role: synthesis
    expected: [claude-coordinator]
    deadline: null
    dispatches: []
    released: [03-synthesis-claude-coordinator.md]
    independence: sequential
  - stage: "04"
    role: review
    label: review round 2, challenge
    expected: [codex-a]
    deadline: null
    dispatches:
      - {participant: codex-a, at: "2026-12-23T12:58:00-08:00", kind: initial}
    released: [04-review-codex-a.md]
    independence: sequential
  - stage: "05"
    role: synthesis
    expected: [claude-coordinator]
    deadline: null
    dispatches: []
    released: [05-synthesis-claude-coordinator.md]
    independence: sequential
  - stage: "06"
    role: review
    label: review round 3, the last
    expected: [codex-a]
    deadline: null
    dispatches:
      - {participant: codex-a, at: "2026-12-23T13:06:04-08:00", kind: initial}
    released: [06-review-codex-a.md]
    independence: sequential

objections:
  - id: codex-a/O1
    class: preference
    raised_in: 01-proposal-codex-a.md
    risk_residual: false
    disposition: resolved in 02
  - id: codex-a/O2
    class: factual
    raised_in: 01-proposal-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O3
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: operator's ruling: a request in words counts for the rest of the chat; the rest as accepted in 05
  - id: codex-a/O4
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: codex-a's words taken into the design under the operator's ruling
  - id: codex-a/O5
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O6
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O7
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 06
  - id: codex-a/O8
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 06
  - id: codex-a/O9
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O10
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved in 04
  - id: codex-a/O11
    class: safety
    raised_in: 04-review-codex-a.md
    risk_residual: false
    disposition: codex-a's words taken into the design under the operator's ruling; web research is in the first version, by searching only
  - id: codex-a/O12
    class: safety
    raised_in: 04-review-codex-a.md
    risk_residual: false
    disposition: resolved in 06
  - id: codex-a/O13
    class: safety
    raised_in: 06-review-codex-a.md
    risk_residual: false
    disposition: codex-a's fix taken into the design under the operator's ruling
round_extensions: []
escalations:
  - at: "2026-12-23T13:10:05-08:00"
    transition: T8
    reason: stage 06 released with O3, O4 and O11 sustained and O13 new; the third and last review round and the round cap are reached
    awaiting: the operator's ruling on O3, on whether web research is in the first step, and on taking codex-a's words for O4, O11 and O13
rulings:
  - at: "2026-12-23T13:45:20-08:00"
    transition: T14 to distilling, then T11 to closed
    ruling: the operator saw the open points and that the fixes for O4, O11 and O13 were taken in without another review. They ruled that a request in their own words counts for the rest of the chat, that the first
      version includes web research, and that the combined deck is the look to start with, with room to swap the look later (ON-039, their words in docs/notes/operator-notes.md)
deferred: []
distilled_to:
  - decision: O1 to O13, the operator's rulings and the chosen look
    doc: docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md
    commit: the commit that closes this thread
```

## Notes

- Stage 01 follows the operator's instruction. codex-a gets their brain dump, their answer about the display, checked facts about Bridge and a
  shared sample scene, and not the coordinator's visual ideas. The coordinator keeps its own proposal outside this repository until codex-a's
  turn is staged, and finishes it before reading that turn.
- Before the first turn the coordinator checked Codex's sandbox directly, without a model turn, in this session (started from Bridge over Remote
  Desktop, not over SSH). A sandboxed command read this repository, was refused a file write, and had no network.
