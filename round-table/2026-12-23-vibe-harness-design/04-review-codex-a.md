---
schema: rt/1
thread: 2026-12-23-vibe-harness-design
stage: "04"
role: review
participant: codex-a
responds_to: [03-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md@1c2e5c3
requests_response_from: []
independence: sequential
captured_at: 2026-12-23T06:46:44-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md@1c2e5c3, 03-synthesis-claude-coordinator.md, bridge/session.py@28bdd0f, bridge/adapters/acp.py@28bdd0f]
status: submitted
---

## Decision delta

- **Verdict:** Seven resolved, three sustained. Apply the safer-option ruling to O2, O7 and O9.
- **Positions changed:** The revised lifecycle and accounting rules address my earlier objections at design level.
- **Blockers:** Incomplete isolation during recovery, ambiguous process ownership and ambiguous MCP names.
- **Next action:** Incorporate the three narrow fixes below before implementation.

## Body

I did not inspect any pending/ directory other than my own.

I authored the earlier objections and none of the revised design. I independently read the revision. Live observations are accepted from the coordinator. Implementation remains unverified.

**O2 — sustained.** Opening §4.1 specifies a deny-all tool list. The revised Tool limits observations explicitly identify capabilities outside that list. Consider an unfinished unrestricted chat with connectors enabled and an already permitted connector operation. Resume restores the saved mode before Bridge can intervene. The recovery recipe does not specify disabling those capabilities. The reported commit/write probe cannot establish that the recovery session is inert for them. Smallest fix: require all four independent capability switches off during settlement, using a separate process if necessary, then restore the intended environment only after settlement. Disclose possible model usage during recovery. I found no evidence establishing the synthesis's one-call upper bound.

**O7 — sustained.** The synthesis acknowledges the remaining counterexample. In one turn, launch background server A through a wrapper, then run foreground command B. Interrupt B just before A's wrapper exits. A satisfies both revised predicates and is killed despite being unrelated. Its descendants can be killed too. Smallest fix: explicitly define Interrupt as terminating all newly detached processes from this turn, disclose that consequence before enabling background execution, and obtain the operator's acceptance of that trade-off. Otherwise disable background execution where ownership cannot be established. The revised ancestry rule resolves the original missed-grandchild case.

**O9 — sustained.** Exact matching still admits a collision under the documented flattening. Configure `files` with tool `two_peek` and `files_two` with tool `peek`. Both become `files_two_peek`. Grant only `mcp__files__two_peek`. An exact string cannot distinguish these identities. Excluding longer prefixes for wildcard grants does not repair this individual grant. Smallest fix: reject ambiguous flattened grants unless Vibe demonstrably rejects the collision or provides another enforceable distinction. Include the colliding pair in acceptance tests.

## Objections

| ID | Class | Disposition and reason |
|---|---|---|
| codex-a/O1 | safety | Resolved. Environment replaces unconditional shell permissions and preserves `never`. |
| codex-a/O2 | safety | Sustained. Settlement lacks explicit isolation of independently switched capabilities. |
| codex-a/O3 | factual | Resolved. Turns maps recoverable failure to interrupted, retaining usability and ordinary queued work. Explicit Send queued remains a separate authorized case. |
| codex-a/O4 | factual | Resolved. Requests remembers early closure, suppresses stale child cards and closes outstanding cards before completion. |
| codex-a/O5 | safety | Resolved. Independent child interruption, retries and bounded shutdown cover parent conflict. |
| codex-a/O6 | factual | Resolved. Separate bounded finalization and compaction paths avoid waiting inside dispatch. |
| codex-a/O7 | safety | Sustained. Same-turn unrelated background processes remain eligible for termination. |
| codex-a/O8 | factual | Resolved. Usage specifies unknown cost for model changes and incomplete accounting, with a final runtime snapshot. |
| codex-a/O9 | safety | Sustained. Flattened MCP identities can coincide. |
| codex-a/O10 | safety | Resolved. Accepted child refusal evidence covers new and resumed sessions, and Blueprints explicitly requires inheritance. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| O1, O3–O6 and O8 design changes | independent | Revised Environment, Turns, Requests and Usage at `1c2e5c3`, compared with `bridge/session.py:449–505` and `bridge/adapters/acp.py:158–215` at `28bdd0f`. |
| O2 recovery gap | inference | Revised Opening §4.1, Environment and Tool limits distinguish the list from independent switches. |
| O2 live recovery behavior and O10 child limits | accepted | Synthesis O2/O10 and revised Resume and Tool limits observations. |
| O7 remaining termination case | inference | Revised job predicates applied to the two-command sequence, also acknowledged in synthesis O7. |
| O9 name collision | inference | Revised Tool limits naming rule applied to the two explicit server/tool pairs. Actual collision handling was not checked. |
| Recovery model-call upper bound | not checked | Synthesis O2 asserts it without a corresponding bound in the revised observations. |
