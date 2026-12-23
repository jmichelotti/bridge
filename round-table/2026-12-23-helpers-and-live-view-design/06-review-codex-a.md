---
schema: rt/1
thread: 2026-12-23-helpers-and-live-view-design
stage: "06"
role: review
participant: codex-a
responds_to: [05-synthesis-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md@48985ad
requests_response_from: []
expected_response_paths: []
independence: sequential
captured_at: 2026-12-23T13:06:04-08:00
authoritative_sources:
  - "docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md@48985ad"
  - "docs/notes/operator-notes.md@48985ad, ON-039"
  - "bridge/ and tests/ at 48985ad, references below"
status: submitted
---

## Decision delta

- **Verdict:** The revised Ask lifecycle is sound. Resolve the remaining authorization and containment boundaries before daily use.
- **Positions changed:** O7, O8 and O12 resolved. O3, O4 and O11 sustained. O13 newly open.
- **Blockers:** Web delegation must have its own authorization. Reader startup needs an enforceable boundary.
- **Next action:** Operator decides grant duration and whether web research belongs in the first release.

## Body

I did not inspect any pending/ directory other than my own.

I authored the original Watch Floor proposal. This review concerns the revised helper design. I made no runtime probes.

### O3 — operator decision

**Inference, ON-039:866.** Draft line 147 says “Both kinds of yes last for the rest of the chat,” which reasonably treats an initial instruction like the operator's preferred one-time card and avoids repeated interruptions. A single request to review one diff also has a natural endpoint, and extending it silently permits unrelated future disclosures. I recommend replacing that sentence with “A request in words covers that assignment unless it expressly grants continuing permission, while a card grant lasts for the chat until revoked or cleared.”

### Three required tests

1. **Authorization and isolation.** Exercise the draft sentence table, pasted instructions, local-only requests followed by web calls, revocation and `/clear`. Use harmless planted markers to verify forbidden information never reaches a helper or web request.
2. **Effective reader restrictions.** On both real harnesses, test fresh and resumed workers against unexpected tools, trusted workspace hooks, outside-folder paths, `.env` access and local web destinations. Verify refusal before any prohibited effect.
3. **Claude lifecycle.** Measure actual progress and timeout behavior, then exercise concurrent questions, lost replies, compaction, queued input, denial, Send now, cancellation and restart. Assert one launch per assignment, no stale approvals, preserved operator input and no orphaned workers.

## Objections

| ID | Class | Disposition |
|---|---|---|
| codex-a/O3 | safety | Sustained for operator decision above. |
| codex-a/O4 | safety | Sustained. Lines 187–188 say “Checked before the brief is sent.” A startup hook may already have executed. Replace with “Exclude executable workspace hooks and plugins before starting or resuming the worker. Then verify its effective tools and file boundaries before dispatch. Refuse unverifiable configurations.” |
| codex-a/O7 | safety | Resolved by lines 121–128, 217–220 and 251–252. |
| codex-a/O8 | safety | Resolved by the explicit no-writing-until-proven gate at lines 205–207. Include autonomous wakeups and queued sends in that proof. |
| codex-a/O11 | safety | Sustained. Line 144 grants permission “for that harness and model.” A folder grant could therefore authorize a web brief containing private findings. Replace with “Grants include `look_in`. Web research requires explicit web authorization. Show the outbound brief when asking. Enable web helpers only where public destinations can be enforced throughout retrieval.” |
| codex-a/O12 | safety | Resolved by lines 167–174 and 251–262. Deny provides an adequate immediate exit. |
| codex-a/O13 | safety | Open. Lines 115 and 219–220 let a cleared conversation retrieve its predecessor's newest report. Scope retrieval to the conversation since the last successful `/clear`, preserving it across compaction. When several assignments qualify, return their identifiers and descriptions instead of guessing. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Startup ordering and O4 risk | independent | `bridge/adapters/vibe.py:340–379` starts and opens before runtime inspection. `tests/test_vibe_options.py:231–236` documents trusted hooks. Exact execution timing remains unverified. |
| O11 disclosure path | inference | Draft 114, 144, 178–191 and 405. The lead supplies the brief. File isolation cannot constrain its contents. |
| O13 conversation boundary | independent | `bridge/adapters/claude.py:492–500,647–653`, `bridge/session.py:440–447` and `tests/test_claude_titles.py:352–353` distinguish changing harness identity from the continuing Bridge session. |
| Resolutions | accepted | Draft provisions cited above, conditional on implementation as written. |
| Proposed tests and actual harness behavior | not checked | Static review only. |
