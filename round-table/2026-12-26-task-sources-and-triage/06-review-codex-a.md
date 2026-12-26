---
schema: rt/1
thread: 2026-12-26-task-sources-and-triage
stage: "06"
role: review
participant: codex-a
responds_to: [05-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md
requests_response_from: []
independence: sequential
captured_at: 2026-12-26T21:41:00Z
authoritative_sources: [docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md, docs/superpowers/plans/2026-12-26-bridge-tasks-come-in.md, docs/superpowers/plans/2026-12-26-bridge-triage-agent.md, docs/superpowers/plans/2026-12-26-bridge-changes-go-back.md]
status: submitted
---

## Decision delta

- **Verdict:** Nine of ten outstanding objections resolved. One sustained and two new safety objections remain.
- **Positions changed:** The revised recovery rules settle the earlier launch, reporting, creation and tick objections. O1 now needs only the operator's ruling.
- **Blockers:** O5, O17 and O18. The operator also decides the disclosed residual risks of O1 and O4.
- **Next action:** Incorporate the three tests below before approving the affected parts.

## Body

I did not inspect any pending/ directory other than my own.

I authored none of the subject. D and P1–P3 refer to the revised design and plans in frontmatter. References are worktree line numbers.

## Objections

| ID | Class | Disposition and evidence |
|---|---|---|
| codex-a/O1 | safety | **Resolved.** D387–389 and P3:93 now fairly disclose permanent loss of an unseen edit. Only the operator's ruling remains. |
| codex-a/O3 | safety | **Resolved.** D380–381, P1:67–68, P3:108–114. |
| codex-a/O5 | safety | **Sustained.** D310–312,340–341, P2:92,164,175–177. The harness accepts the prompt and `prompted` becomes false. Bridge dies before recording `prompt_is=sent`. Recovery restores the offered text as unknown. Sending it now grants operator authority. Add `test_unknown_prompt_keeps_its_origin`: `End Bridge after saving prompted=False but before saving prompt_is=sent. On recovery, an unknown offer draft, edited or unchanged, has origin offer whenever it is sent again. Its helper request requires a card.` |
| codex-a/O7 | safety | **Resolved.** D371–373, P3:122,126–127. |
| codex-a/O8 | safety | **Resolved.** D306–312, P2:88–96,161–176. The separate authority issue remains under O5. |
| codex-a/O10 | factual | **Resolved.** D332–336,409, P2:88–92,224–226. |
| codex-a/O13 | safety | **Resolved.** D362,365, P3:38,64–68,94. |
| codex-a/O14 | safety | **Resolved.** D363, P3:76,96,137. |
| codex-a/O15 | safety | **Resolved.** D290, P1:264, P2:136. |
| codex-a/O16 | factual | **Resolved.** D342, P2:162,178. |
| codex-a/O17 | safety | **Sustained, new.** D363 and P3:20,95 explicitly retry when the previous value returns. Bridge changes A to B, loses the answer, and the operator deliberately restores A on the phone. Retrying silently undoes that edit, potentially hours later. Add `test_an_edit_back_to_the_old_value`: `After an unanswered write, if the remote value equals the old value but its revision changed or cannot be established, retain both versions and ask before retrying.` |
| codex-a/O18 | safety | **Sustained, new.** P3:76,108–114. Creation persists the mark and time without specifying the submitted field values. Bridge submits A, the operator edits locally to B, the answer disappears and the phone changes A to C. Linking by mark alone provides no agreed baseline for B versus C. Add `test_both_edit_during_creation`: `Persist the submitted fields with making before POST. On recovery of a unique match, compare current local and remote fields against that snapshot. Preserve B and C as a choice, including after restart.` |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Revised safeguards and dispositions | independent | Direct inspection of the document lines cited above. |
| Remaining failure sequences | inference | Separate persistence steps in O5, indistinguishable histories in O17 and missing creation snapshot in O18. |
| Vikunja source and runtime behaviour | not checked | No network, probes, execution, private notes or credentials inspected. |

**Approval.** I would let the operator approve part 1 as written, part 2 after O5 and their O4 ruling, and part 3 after O17–O18 and their O1 ruling.

**Try first.** Run the throwaway tag contracts on both systems, then interrupt real persistence between launch stages and exercise the two-client recovery tests before enabling task writes.