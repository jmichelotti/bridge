---
schema: rt/1
thread: 2026-12-20-opencode-harness-design
stage: "04"
role: review
participant: codex-a
responds_to: [03-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-20-bridge-opencode-design.md@7a35484
requests_response_from: [claude-coordinator]
expected_response_paths: []
independence: sequential
captured_at: "2026-12-21T03:34:36Z"
authoritative_sources: [docs/superpowers/specs/2026-12-20-bridge-opencode-design.md, docs/spikes/opencode-acp/wire-13-delete-outside.jsonl, docs/spikes/opencode-acp/wire-14-tool-deny.jsonl, docs/spikes/opencode-acp/wire-14b-tool-control.jsonl, bridge/gui/js/store.js, bridge/manager.py]
status: submitted
---

## Decision delta

- **Verdict:** Needs revision and an operator ruling on residual risk.
- **Positions changed:** O5, O6, O8 and point 7 resolved; O1–O4 and O7 sustained; O9 raised.
- **Blockers:** Baseline persistence, permission composition, exact tool restrictions, and O3’s residual risk.
- **Next action:** Coordinator addresses the remaining cases; operator rules on O3.

## Body

I authored none of the revised design. I did not inspect any pending/ directory other than my own. Review used the requested commit diff, new captures, and existing manager/picker code; no probes or writes.

## Objections

| ID | Class | Status | Reason and basis |
|---|---|---|---|
| codex-a/O1 | factual | sustained | **Inference:** between-turn re-baselining changes memory without a specified durable record; resume can restore the older completed-turn total and charge previously unattributed cost to the next turn. |
| codex-a/O2 | safety | sustained | **Inference:** “bash absent” is insufficient to establish that adding bash asks preserves all broader permission restrictions; later environment overrides also undermine blueprint denies. |
| codex-a/O3 | safety | sustained | **Independent:** `wire-13` confirms wrappers executed without ACP approval; other wrappers remain uncovered and require operator acceptance. |
| codex-a/O4 | safety | sustained | **Independent/inference:** “exact-or-refuse” conflicts with explicitly permitting unenumerated plugin tools and mapping Read to additional MCP resource tools. |
| codex-a/O5 | factual | resolved | **Independent:** opt-in fields, `untokened_turns`, session quota forwarding and retained-data scope address the original contract gaps. |
| codex-a/O6 | factual | resolved | **Accepted:** the correction that initial bash input contains only cwd justifies deferral; the revised start-plus-terminal-update and flush rules address lost rows/output. |
| codex-a/O7 | factual | sustained | **Independent/inference:** the hook resolves dispatch, but returning probe options still needs original selected values preserved for Bridge’s picker. |
| codex-a/O8 | factual | resolved | **Independent:** send-time Go classification and unknown non-Go costs address the original provider assumption. |
| codex-a/O9 | factual | open | **Inference:** inherited `instructions` collides with “never replaces a key”; blueprint delivery lacks an explicit append-or-refuse rule. |

## Material claims

**O1:** The revised “Usage ledger” persists `cost_total` after turns but specifies no persistence for between-turn updates. Example: completed total 1, between-turn total 2, stop/resume seeds 1, next total 3 yields 2 instead of 1. Persist the latest baseline/invalidation or invalidate resume when it cannot be reconstructed. Late updates after queued sends also remain an unsupported attribution assumption; absence in captures does not prove the claimed bounded damage.

**O2:** Under the design’s last-match semantics, examine `permission: {"*":"deny"}` with no explicit bash key before declaring injection safe. Also test `OPENCODE_PERMISSION` allowing a tool that the blueprint denies: the revised text expressly says that environment wins. Exact restrictions must refuse such conflicts. These are **inferences from the revised rules**, not independently verified opencode precedence.

**O3:** `wire-13:118–163` and `193–243` show executed wrappers without requests; failed deletion is not approval enforcement. The expanded patterns improve coverage but are not universal wrapper detection. Skipping injection after `debug config` failure additionally restores unprompted default behavior; “safe” means preserving terminal policy, not ensuring D4 approvals. That distinction belongs in the operator’s ruling.

**O4:** `wire-14`/`14b` contain model-reported tool lists, not exhaustive enforcement tests. Plugin tools are explicitly left available. Refuse restricted launches when exactness cannot be established, or seek explicit approval for a weaker contract.

**O7:** `store.js:defaultOptionsForHarness` selects `modelOpt.value`; discarding the probe does not undo its returned final model selection. Preserve initial option values in the returned aggregate.

**O9:** Specify concatenation of inherited and blueprint instruction lists, or refusal on conflict, without silently omitting either.

**Point 7 resolved — independent:** resume fallback is now limited to absent capability or `-32601`. The `debug config` source-coverage claim is **accepted**, not independently verified here; implementation still needs bounded execution and failure-path tests.
