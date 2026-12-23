```yaml
schema: rt/1
thread: 2026-12-23-vibe-harness-design
stage: "01"
role: proposal
participant: claude-coordinator
responds_to: []
subject: docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md@28bdd0f
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/02-review-codex-a.md]
captured_at: 2026-12-23T06:40:48-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md, AGENTS.md, docs/notes/operator-notes.md]
status: submitted
```

## Decision delta

- **Verdict:** I propose the design at `28bdd0f` for building, and want it challenged first.
- **Positions changed:** none. The operator approved the outline, the rule change and the spending caps.
- **Blockers:** none known.
- **Next action:** `codex-a` reviews (stage 02).

## Body

I ran the probes and wrote the design, so nothing in it is independently checked. Please press hardest on:

1. **Acting without a card.** The environment overrides (`ssh`, auto-approve, a repo's own settings), trust, the three modes, subagents
   that outlive their parent, and the time between a resume and Bridge's checks. Is there a path where Vibe acts and the operator sees nothing?
2. **Resuming a session whose turn was still running.** Vibe goes on with it about a second later. Is interrupting it first enough?
3. **Session states.** Compare with `bridge/session.py` and `bridge/adapters/codex.py`: the turn held open for subagents, a child's card after the
   parent's turn, compaction outside a turn, `failed` turns that keep the session, a queued message sent as a turn ends. Which can leave a session stuck?
4. **Processes.** One job object per session, created suspended. Interrupt ends only processes that lost their parent since it was pressed. What does this
   end that it should not, or miss?
5. **Usage.** Differences of running totals, subagents added, and the list of unknown cases. Any double count, or an unknown shown as zero?
6. **Blueprint tool limits.** Anything silently broader than the list?
7. **The mistakes of ON-036.** The two Codex threads and ON-036 list what reviewers found. Which of them would this design repeat?

Challenge rather than merely endorse. Number and classify objections, and declare a basis for each material claim.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Everything under "What was observed" | independent | live probes on vibe 3.1.0, 2026-12-23 |
| `enabledTools` refuses every unlisted built-in tool | independent for commands and files; inference for the rest | live probe; Vibe's own source |
| A process created suspended cannot escape its job | not checked | Windows documentation; a test is planned |
