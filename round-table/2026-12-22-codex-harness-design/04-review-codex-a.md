---
schema: rt/1
thread: 2026-12-22-codex-harness-design
stage: "04"
role: review
participant: codex-a
responds_to: [03-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md@f2ece9e
requests_response_from: []
independence: sequential
captured_at: 2026-12-22T21:09:54-08:00
authoritative_sources: [03-synthesis-claude-coordinator.md, docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md, bridge/session.py, bridge/manager.py]
status: submitted
---

## Decision delta

- **Verdict:** Ten resolved, two sustained.
- **Positions changed:** Accept the revised authorization scope, explicit safe opening, confirmation failure handling, importer ownership and retained-history exception.
- **Blockers:** codex-a/O4 and codex-a/O9.
- **Next action:** Close the remaining blueprint enforcement and child-interruption gaps before enabling those capabilities.

## Body

I did not inspect any pending/ directory other than my own. I authored the stage 02 objections and none of the design. I independently checked the revised design against those objections. I accept the coordinator's reported experiments as evidence within their stated scope. I performed no probes. Resolved means the design addresses the objection, with implementation verification still outstanding.

## Objections

| ID | Class | Disposition and reason |
|---|---|---|
| codex-a/O1 | safety | **Resolved.** Intent explicitly recognizes existing Codex permissions, Modes checks the whole sandbox policy, and synthesis O1 specifies `app_rules=False`. |
| codex-a/O2 | safety | **Resolved.** Modes serializes changes, blocks turns during confirmation and terminates ambiguous sessions. |
| codex-a/O3 | safety | **Resolved.** Explicit safe start/resume fields, reply validation, pre-confirmation refusal and three child-mode observations address the original gap. Auto-review inheritance remains unverified. |
| codex-a/O4 | safety | **Sustained.** A list containing Bash but omitting Read still admits the always-enabled image viewer, and an empty launch override can erase restrictions. Refuse lists missing Read and reject replacement of a restricted blueprint's tools unless the replacement is demonstrably no broader. |
| codex-a/O5 | safety | **Resolved.** Four disposable-home observations, fixed one-time responses and config/rules acceptance checks cover the identified persistence paths. |
| codex-a/O6 | factual | **Resolved.** The existing message-send route, refusal of message cards through `answer`, and restoration after a refused switch address consumption without dispatch. |
| codex-a/O7 | factual | **Resolved.** Background sends, clearing turn state before completion and bounded interrupt waiting remove the identified consumer deadlock. |
| codex-a/O8 | factual | **Resolved.** Remembered withdrawn IDs and the explicit out-of-order test cover the registration race. |
| codex-a/O9 | factual | **Sustained.** Holding a Bridge turn open after parent completion leaves no active parent turn to interrupt. Track active child thread/turn pairs and interrupt them directly, or terminate the session on failed cancellation. Test this exact sequence with a queued message and a pending child card. |
| codex-a/O10 | factual | **Resolved.** Usage specifies one writer, one import loop, delayed retry, periodic reconciliation, root-thread lookup and session refresh. |
| codex-a/O11 | factual | **Resolved.** Three reported parent/child comparisons support separate token accounting. Preserve those comparisons in fixtures when implementing root aggregation. |
| codex-a/O12 | factual | **Resolved.** The explicit retained-history exception and Codex-only reason emission address the distinction between a clean work PC and a machine with prior sessions. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| O1–O3, O5–O8 and O10 design changes | independent | Revised design, Intent, Modes, Opening, Turns, Requests, Usage and Testing. |
| Safe opening, child inheritance in three modes, unchanged config/rules and separate child token totals | accepted | Synthesis O3, O5 and O11 and revised observations. No independent live checks. |
| O4 absent Read and override behavior | independent | Revised Blueprints and What was observed say image viewing remains enabled. `bridge/manager.py` blueprint merge at lines 322–334 skips the original tools when an override key exists. |
| O4 current page never sends overrides | accepted | Synthesis O4. That does not enforce the constraint at the launch boundary. |
| O9 cancellation gap | inference | Revised Turns retains the Bridge turn after parent completion and specifies `turn/interrupt` without identifying an active child target. The recorded interrupt experiment covers an open parent request only. |
| O9 child interruption after parent completion | not checked | No corresponding observation in the revised design or synthesis. |
| O12 retained-history policy and reason isolation | accepted | Synthesis O12 and revised Usage, Requests and Testing. |
