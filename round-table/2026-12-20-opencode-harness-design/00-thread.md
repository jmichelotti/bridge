```yaml
schema: rt/1
thread: 2026-12-20-opencode-harness-design
topic: Pressure-test the draft design for opencode as a third Bridge harness (ON-024) before the operator approves it
opened: 2026-12-20
state: closed
resolution: accepted
coordinator: claude-coordinator
coordinator_backup: null
lease_acquired: 2026-12-20T19:25:00-08:00
lease_expires: 2026-12-21T19:25:00-08:00
integration_owner: claude-coordinator
round_cap: 6
current_stage: "06"
retrofitted: false
dispatch: driven
commit_note: committed on operator instruction 2026-12-20 after the thread closed (operator answer "Commit it now")

participants:
  - id: claude-coordinator
    tool: Claude Code (Claude Opus 5.5), the operator's implementing session
    state: active
    capabilities: files, shell, git (local commits only, per AGENTS.md), network
    envelope:
      reads: [whole repository]
      write: 00-thread.md, 01-proposal-claude-coordinator.md, 03-synthesis-claude-coordinator.md, moves out of pending/
      probes: none in this thread
      prohibitions: push, UCP, credentials, other repositories
      granted: 2026-12-20
  - id: codex-a
    tool: codex-cli 0.155.1, gpt-6-astra, effort medium (round-table/config.json)
    state: no-file-access
    capabilities: none declared; driven, codex exec --sandbox read-only (no-file-access, no network)
    envelope:
      reads: [round-table/2026-12-20-opencode-harness-design/00-thread.md, released turns, docs/superpowers/specs/2026-12-20-bridge-opencode-design.md@3224e8c, docs/superpowers/specs/2026-12-11-bridge-design.md, AGENTS.md, docs/notes/operator-notes.md (ON-024), bridge/ source, tests/, docs/spikes/opencode-acp/]
      write: none directly; the driver saves pending/codex-a/<NN>-<role>-codex-a.md, at most one file per stage
      probes: none
      prohibitions: git-write, UCP, credentials, network, writing any file, peers' pending/
      granted: 2026-12-20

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
    deadline: 2026-12-20T23:59:00-08:00
    dispatches:
      - {participant: codex-a, at: "2026-12-20T19:28:00-08:00", kind: initial}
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
    deadline: 2026-12-20T23:59:00-08:00
    dispatches:
      - {participant: codex-a, at: "2026-12-20T20:08:00-08:00", kind: initial}
    released: [04-review-codex-a.md]
    independence: sequential

  - stage: "05"
    role: synthesis
    expected: [claude-coordinator]
    deadline: null
    dispatches: []
    released: [05-synthesis-claude-coordinator.md]
    independence: null
  - stage: "06"
    role: review
    label: challenge
    expected: [codex-a]
    deadline: 2026-12-21T01:00:00-08:00
    dispatches:
      - {participant: codex-a, at: "2026-12-20T20:58:00-08:00", kind: initial}
    released: [06-review-codex-a.md]
    independence: sequential

objections:
  - id: codex-a/O1
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O2
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O3
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: true
    disposition: operator-risk-accepted
  - id: codex-a/O4
    class: safety
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O5
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O6
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O7
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O8
    class: factual
    raised_in: 02-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O9
    class: factual
    raised_in: 04-review-codex-a.md
    risk_residual: false
    disposition: resolved
  - id: codex-a/O10
    class: safety
    raised_in: 06-review-codex-a.md
    risk_residual: false
    disposition: operator-accepted-fix
escalations:
  - at: "2026-12-20T20:20:00-08:00"
    transition: T8 (stage-complete to needs-operator)
    reason: challenge stage 04 released with sustained objections O1 O2 O3 O4 O7 and new open O9; O2 O3 O4 are safety and surface individually; O3 is risk_residual
  - at: "2026-12-20T21:10:00-08:00"
    transition: T8 (stage-complete to needs-operator)
    reason: challenge stage 06 released with one sustained safety objection O10 (mode changes in a restricted blueprint session could select an agent whose rules restore denied tools); round_cap of 6 stages reached
deferred: []
superseded: []
round_extensions:
  - at: "2026-12-20T20:35:00-08:00"
    by: operator
    stages: ["05 synthesis (claude-coordinator)", "06 challenge (codex-a)"]
    reason: operator ruled on the stage-04 escalation and directed one more round to check the fixes
operator_rulings:
  - at: 2026-12-20
    ruling: operator asked for a round table with gpt-6-astra at medium before approving; accepted spec recommendations D1-D4; asked that opencode run Agent Blueprints (D5 reworked in 3224e8c)
  - at: "2026-12-20T20:35:00-08:00"
    transition: T14 (needs-operator to collecting)
    ruling_verbatim: accept your recommendations, then run one more round
    scope: the coordinator's stage-04 recommendations - O2 (add ask rules only when no resolved permission rule can cover bash; refuse blueprint tool lists when OPENCODE_PERMISSION is set; refuse to open when the resolved config is unreadable), O3 (wrapped-interpreter residual accepted as in Stage 1), O4 (refuse restricted blueprints when plugins are configured; Read including MCP resource reads accepted as a documented limit), O1 (no cost baseline across resume), O7 (probe returns initial values), O9 (concatenate instructions)
  - at: "2026-12-20T21:20:00-08:00"
    transition: T14 (needs-operator to distilling)
    ruling_verbatim: yes, accept the O10 fix and write the plan
    scope: O10 fix (restricted blueprint sessions refuse mode changes to agents with their own permission or tools rules, before set_config_option) plus the three hardening points; the operator approved the spec and directed the plan
distilled_to:
  - decision: opencode harness design, all dispositions O1-O10 and decisions D1-D5
    owner: docs/superpowers/specs/2026-12-20-bridge-opencode-design.md
    commit: 05a83dc
```

## Topic

Whether the draft design `docs/superpowers/specs/2026-12-20-bridge-opencode-design.md` (at
`3224e8c`) is sound enough for the operator to approve. It adds opencode as a third harness,
registered only where `opencode` is on PATH, and it must leave a claude + agy machine unchanged.

## Current state

`closed`. See Resolution.

## Resolution

Accepted by the operator on 2026-12-20. Every objection is resolved, operator-risk-accepted
(O3), or closed by an operator-accepted fix (O10). The decisions are distilled into
`docs/superpowers/specs/2026-12-20-bridge-opencode-design.md` at `05a83dc`. The thread is
closed (T11 after T14).
