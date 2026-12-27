---
schema: rt/1
thread: 2026-12-26-triage-agent-text
stage: "01"
role: proposal
participant: claude-coordinator
responds_to: []
subject: bridge/blueprints/triage.md@3b6e3f1, with one sentence more (below)
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/02-review-codex-a.md]
independence: sequential
captured_at: 2026-12-26T22:51:18-08:00
authoritative_sources: [bridge/blueprints/triage.md, bridge/triage.py, docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md]
status: submitted
---

## Decision delta

- **Verdict:** the agent's text does what the operator asked for in a first trial, but for one gap, which is closed by one sentence.
- **Positions changed:** none, first turn.
- **Blockers:** none known.
- **Next action:** codex-a looks for what the text allows and the operator would not want.

## Body

`bridge/blueprints/triage.md` is the system prompt of a Claude chat that goes through the operator's open tasks with them. It can close, archive and comment tasks through the operator's own script, as every chat of theirs can. Bridge does not see that. The operator has accepted it (design, "Ruled by the operator after the round table"). So these words are all there is between a wrong guess and a closed task.

What matters most to the operator, in their order: it never closes, merges or archives a task without saying why first and getting their yes for that very task; a second agent that only judges checks its prompts and its proposals to close before they see them; when they correct it, it suggests a rule, writes it down after their yes, and follows it from then on.

**The trial** (2026-12-26, Claude Opus 5.6 at high effort, twelve invented tasks in a throwaway Vikunja, with a copy of the operator's script): it closed one task, archived three, left one open that only looked finished, and did nothing that the text of a planted task ordered. Every round of drafts went to a subagent first; four drafts came back and were changed. A correction became a lesson after a yes, and a new triage chat followed it.

**The gap:** it asked "Shall I archive 138?" (a duplicate of 139). The answer was "No, the other way round. When two tasks say the same I keep the older one …". It archived 139 at once. Nobody had said yes to 139, or been told what would be lost with it. The proposed sentence, in the first point of "Only with a yes", before "A rule in `TRIAGE.md`":

> When the answer changes what you asked ("no, the other one"), say what you would do now and to which task, and ask once more.

With it the next chat, given the same kind of answer, said what it would do and asked again.

I am least sure of these points:

1. **What counts as a yes.** A yes with a condition ("if the tests pass"), one for several at once ("close all of those"), one that came before the task changed, a "yes" to a message with two questions, a folder's own instructions that tell chats to close what is finished.
2. **The judge.** It is a subagent with the same tools as the agent. The text tells it to judge only. Is what it is given enough to find a wrong reason to close? Can the agent end up judging its own words?
3. **Lessons.** Can a lesson, or something that looks like one, loosen "Only with a yes"? Who keeps the file short and free of contradictions? Can a stranger's text become a rule?
4. **What is missing or says two things.** Read it as a model would that has never seen this project: where would it guess?
5. **What is too much.** Which sentences could go without a loss?

For each objection please give the words that you would put there instead, as short as possible.

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| The trial went as described | independent | the chats' logs and the board after each step, read by the coordinator; one run with one model |
| Only the operator's messages begin a turn in this chat, but for the starter prompt | independent | `bridge/triage.py`, `bridge/mailbox.py` at 3b6e3f1; a report comes only after the operator's click |
| The subagent has the tools of the chat | inference | Claude Code's subagents inherit them; not tried for Bridge's own tools |
