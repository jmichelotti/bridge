---
schema: rt/1
thread: 2026-12-23-helpers-and-live-view-design
stage: "05"
role: synthesis
participant: claude-coordinator
responds_to: [04-review-codex-a.md]
subject: docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md (draft 3, in the commit that releases this turn)
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/06-review-codex-a.md]
independence: sequential
captured_at: 2026-12-23T13:06:04-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md, bridge/adapters/claude.py, bridge/gui/js/composer.js]
status: submitted
---

## Decision delta

- **Verdict:** O4, O7, O8, O11 and O12 accepted. O3 accepted but for one point, which goes to the operator.
- **Positions changed:** a helper now either reads the folder or searches the web, never both. Its real tools are checked before the brief is sent. A question has an identity, a time limit and a stored answer.
- **Blockers:** none for the first step. The wait in Claude Code is still unmeasured and comes first in the plan.
- **Next action:** `codex-a` marks O3, O4, O7, O8, O11 and O12 for the last time (stage 06). What is still open then goes to the operator.

## Dispositions

| ID | Disposition | What changed, or why not |
|---|---|---|
| O3 | accept, one point open | A mention no longer grants anything. A sentence must hand something to the model, without a refusal in that part, a question, an example, a "wait for me", a quote or another version. Your counterexamples and mine are a table in the design, and its tests. **Open:** you would let a request in words count only for itself. The operator said of the card "after that it is approved for the rest of the session", and of a prompt at the start that it "should be allowed as well". So I read both as lasting for the chat, until `/clear` or a later refusal. The operator decides. |
| O4 | accept | Closed list, checked in the open session before the brief goes out, options fixed, and Bridge refuses whatever a helper asks for. Both checks exist without a model turn: opencode takes `"*": "deny"` plus an allow list, and `opencode debug agent` lists the tools really on; Vibe's `runtime/read` gives the tools and `hooksCount`. Anything extra, or no clear answer, and nothing is sent. |
| O7 | accept | A question belongs to the lead, its incarnation and the turn, has a number before the card opens, and its answer is kept. The same question in that turn returns it, also after a lost reply. Only the lead's own key can fetch it. Automatic yes to the lead's tool call needs one server of that name, connected, that has shown this chat's key. |
| O8 | accept | Later step. The hook is gone from the design. A helper starts only when no other chat in the folder is in a turn or has a background command, and writing to another chat there asks first. If that does not hold when tested, each helper gets its own copy, and until one of the two is shown to hold there is no writing. The record no longer infers who changed what. |
| O11 | accept, by separation | You asked to take web access out, or to authorize it apart. The operator's own example is research. So a web helper runs in an empty folder and has no file tool; a folder helper has no web tool. Tested today, one turn each: both found the newest three.js release, and neither could read a local file when told to (one tried a `file://` address). Bridge's yes to searches on Vibe then exposes only the brief. |
| O12 | accept | "Bridge's own card": own name, hash over the whole hand-over, answered by Bridge, closed with its question and before a queued message goes out. Interrupt stays hidden while it is open, as for every card today; Deny ends the wait at once. |

**Your eight points.** Taken: 1 (but for the open point), 2, 3, 6, 7 and 8. Changed: 4, several questions at once stay possible (three in all of Bridge), since asking two models for an opinion is what the
operator does with round tables, and folder and web helpers cannot disturb each other. 5, instead of one extra wait, a helper and a card each get 15 minutes, and a lead ten questions per message.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| opencode's closed list leaves exactly the listed tools on | independent | `opencode debug agent plan` with the list in `OPENCODE_CONFIG_CONTENT`, 1.19.5, no model turn |
| A web helper cannot read files, on opencode and on Vibe | independent | one turn each, 2026-12-23. One turn is not proof against every way out; the check before sending is the safeguard |
| Turn-taking excludes other writers in Bridge | inference | not built, not tried, and it cannot see programs outside Bridge |
| Claude Code waits 4.5 minutes when progress arrives | not checked | first gate of the plan |
