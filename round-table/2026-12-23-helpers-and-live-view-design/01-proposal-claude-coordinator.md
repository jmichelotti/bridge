---
schema: rt/1
thread: 2026-12-23-helpers-and-live-view-design
stage: "01"
role: proposal
participant: claude-coordinator
responds_to: []
subject: docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md@439e17c
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/02-review-codex-a.md]
independence: procedurally-independent
captured_at: 2026-12-23T12:42:08-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md, docs/notes/operator-notes.md]
status: submitted
---

## Decision delta

- **Verdict:** Bridge offers each chat a small tool server. A helper is an ordinary Bridge session linked to the chat that called it. One feed drives a 2D and a 3D view.
- **Positions changed:** none, first turn.
- **Blockers:** none known. Nothing is built, and the operator has not approved the design.
- **Next action:** codex-a reviews the full design.

## Body

The proposal is the design document at the commit above, with its mockups in `mockups/2026-12-23-deck/`. I finished its visual part, mockups included, before
reading `01-proposal-codex-a.md`. I have read that turn since, and changed nothing because of it yet.

I am least sure of these points, in this order:

1. **Permission from the operator's words.** The lead quotes them, and Bridge checks that they were typed in this chat and name the harness or model.
2. **A report starts a turn in the lead's chat.** Loops, the operator's own queued message, Interrupt, an open card and a restart all meet here.
3. **The rank table.** Whether each harness's mode really gives a helper no more than its lead has, counting its own tool servers, hooks and settings.
4. **One working helper per folder,** while the lead itself may still edit.
5. **Showing a round table's reviewer** from the driver's command line, which codex-a/O2 already questions. The design relies on the command's end, also in the background.
6. **The order of work,** and whether the first step is small enough and still useful.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Codex, opencode and Vibe each called a tool on one shared HTTP server from a plain sentence, and listed it again after a resume | independent | throwaway probes on Bridge's own adapters, 2026-12-23; results in the design's "What was observed" |
| Claude Code connects to it | independent | the SDK's `get_mcp_status`. No Claude model turn was run, so calling it is not checked |
| agy accepts such a server | inference | its recorded capabilities only |
| Vibe ends a tool call after 60 s | independent | measured, and in its source |
| The views can meet their budget | inference | the mockups come near it on the personal PC, on a hidden desktop only |
