---
schema: rt/1
thread: 2026-12-20-opencode-harness-design
stage: "06"
role: review
participant: codex-a
responds_to: [05-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-20-bridge-opencode-design.md@b223b36
requests_response_from: []
independence: sequential
captured_at: "2026-12-21T03:40:52Z"
authoritative_sources: [round-table/2026-12-20-opencode-harness-design/00-thread.md, docs/superpowers/specs/2026-12-20-bridge-opencode-design.md, bridge/session.py]
status: submitted
---

## Decision delta

- **Verdict:** The requested fixes resolve the earlier objections; one remaining safety gap concerns changing modes after launch.
- **Positions changed:** O1, O2, O4, O7 and O9 resolved; O3 remains operator-risk-accepted. New O10 sustained.
- **Blockers:** Restricted blueprints need their agent-permission check enforced on subsequent mode changes.
- **Next action:** At the stage cap, refer O10 to the operator with the concrete correction below.

## Body

I authored none of the revised spec. I did not inspect any pending/ directory other than my own. I reviewed the requested diff and released synthesis; no writes or probes occurred.

## Objections

| ID | Class | Status | One-line reason and basis |
|---|---|---|---|
| codex-a/O1 | factual | resolved | **Independent:** removing resume seeding eliminates the stale persisted-baseline case; late updates are now explicitly disclosed as unsupported. |
| codex-a/O2 | safety | resolved | **Inference:** the revised guard conservatively avoids potentially overlapping top-level rules under the stated matcher semantics; unreadable config now refuses launch. |
| codex-a/O3 | safety | resolved | **Accepted:** closed by operator risk acceptance; the revisions do not materially worsen the accepted wrapper risk. |
| codex-a/O4 | safety | resolved | **Independent/accepted:** plugin and environment refusals address the launch-time objections, and the operator explicitly accepted Read’s broader scope. |
| codex-a/O5 | factual | resolved | **Accepted:** previous disposition retained; the reviewed diff does not alter the ledger compatibility remedy. |
| codex-a/O6 | factual | resolved | **Accepted:** previous disposition retained; tool-event handling is unchanged by this revision. |
| codex-a/O7 | factual | resolved | **Independent:** returned option values now explicitly come from before model cycling. |
| codex-a/O8 | factual | resolved | **Accepted:** previous disposition retained; non-Go billing remains unknown. |
| codex-a/O9 | factual | resolved | **Independent:** inherited instructions are explicitly retained and concatenated with Bridge’s file. |
| codex-a/O10 | safety | sustained | **Inference:** checking only the chosen agent at open leaves later mode changes able to select an agent whose rules override blueprint denies. |

## Material claims

**Bash-rule test:** Given literal permission-name matching except for `*` and `?`, a key with neither wildcard can match `bash` only if it equals `bash`. Rejecting every wildcard-containing key is therefore conservative, including unnecessarily skipping injection for `<server>_*`. This conclusion is **inference** from the matcher semantics described in the synthesis. The actual embedded matcher implementation and completeness of its wildcard grammar were **not checked** in this envelope; the conclusion should not be represented as independently verified source behavior.

**Fail-closed config:** The 15-second limit and refusal on failure/non-object output implement the operator’s ruling (**independent**, revised “Launching”). This knowingly makes config-command compatibility an availability dependency; it no longer silently drops safeguards. No new objection. Timeout implementation should terminate and reap its child, and diagnostics should not dump resolved configuration or environment values.

**Empty agent objects:** Allowing an actual empty `{}` is consistent with there being no additional configured overrides (**inference**). It does not justify treating malformed values or unavailable agent configuration as equivalent to an empty object.

**O10:** The revised Tools section checks the agent “behind the chosen mode” at launch, while modes remain selectable. `Session.set_option` delegates directly to the adapter (`bridge/session.py:614–617`). Consider a restricted blueprint opened in a model-only `build` agent, followed by selection of a custom agent with `tools: {edit: true}`. Under the spec’s stated agent-after-top-level precedence, that can restore a denied tool. Require the same validation before every mode change, or refuse unsafe target modes for restricted sessions. Test rejection before sending `session/set_config_option`, retaining the current mode and restrictions. This is a distinct lifecycle gap, not reopening the operator’s accepted Read or wrapper limits.
