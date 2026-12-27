---
schema: rt/1
thread: 2026-12-26-task-sources-and-triage
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md
requests_response_from: []
independence: sequential
captured_at: 2026-12-26T21:23:41Z
authoritative_sources: [docs/notes/operator-notes.md, AGENTS.md, docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md, docs/superpowers/plans/2026-12-26-bridge-task-sources.md, docs/superpowers/plans/2026-12-26-bridge-triage-agent.md, bridge/backlog.py, bridge/server.py, bridge/helpers.py, bridge/helper_words.py, bridge/toolserver.py, bridge/mailbox.py, bridge/session.py, bridge/manager.py, bridge/blueprints.py, bridge/gui/js/backlog.js, bridge/gui/js/handoff.js, bridge/gui/js/markdown.js, bridge/gui/js/chat.js]
status: submitted
---

## Decision delta

- **Verdict:** Revise before approval. The proposed recovery rules can silently discard edits or associate unrelated tasks.
- **Positions changed:** First review. I would split part 1 and move interactive triage forward.
- **Blockers:** O1–O8 before enabling the affected writes or launches. O9–O11 before promising reliable cross-computer sorting, reporting and implementation in order.
- **Next action:** Specify the failure cases below as acceptance tests and bring the remaining write risks to the operator explicitly.

## Body

I did not inspect any pending/ directory other than my own.

I authored none of the subject. D denotes the design, P1 the task-sources plan and P2 the triage-agent plan. References below give line numbers in the supplied worktree. Each objection is open.

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O1 | safety | **Unconditional writes.** D100–102,180–186, P1:133–135. A reads, B adds a reminder or assignee, A writes priority carrying the old arrays. B's addition disappears under the stated 2.7.0 behaviour. Two computers editing the same title can likewise both pass their reads and overwrite one another. Require a verified fixed version and omit the arrays there. Keep contested fields read-only unless conditional writes become available or the operator explicitly accepts the remaining race. Test interleaved clients. |
| codex-a/O2 | safety | **False agreement.** P1:246,282,286. Bridge sends `x < 5`, loses the reply, the phone changes it to `x > 5`. Letters and digits match. The plan suppresses the choice. A subsequent edit can erase the phone change. Require exact equality or a proven lossless normalization, otherwise preserve both and ask. |
| codex-a/O3 | safety | **Creation recovery guesses identity.** D193, P1:138,285. A POST succeeds, its reply disappears, the task closes before the next look. No open match means another POST. Conversely a failed POST followed by an unrelated same-title phone task links the wrong task. Use a durable remote creation identifier if supported. Otherwise retain uncertain creations for explicit reconciliation, with no automatic retry or adoption. |
| codex-a/O4 | safety | **Approval is only prose.** D287–299,333, P2:126,136–137,220–222. A linked page persuades the agent to call `note_tasks` on valid tasks. Bridge sends tags without displaying the proposed changes first. Require a Bridge confirmation bound to the exact changes. Keep source-changing scripts outside unattended turns and require an operator approval path for them too. |
| codex-a/O5 | safety | **Prompt authority has alternate routes.** D316–320, P2:150–155, `chat.js:809–830,1347–1349`, `markdown.js:359–366,537–546`, `helpers.py:225–243`. A triage response repeats outside instructions in a plain prompt fence. Ordinary handoff, or sending an offer through the composer, makes a helper request count as the operator's. Preserve untrusted origin across every triage handoff and composer draft, including edits. Require a card for helper authority derived from those messages. |
| codex-a/O6 | safety | **The key follows an editable address.** D213–217, P1:21,126,278,300. Configure A, change the address to B, leave the key file alone. The next look sends A's key to B even if pending tasks stay isolated. Bind credentials to a canonical endpoint and require a new binding before contacting a changed endpoint. Test the receiving server's headers with invented keys. |
| codex-a/O7 | safety | **Stale decisions.** P1:237,282,303,328–330. The editor shows local A and remote B. A look replaces B with C while the operator clicks Keep mine. The request identifies no displayed version and can authorize overwriting C. Likewise an apparently unclaimed task can acquire a Doing stage before the final read and then move to Done without confirmation. Bind choices and confirmations to reviewed values and re-prompt on change. |
| codex-a/O8 | safety | **Launch happens before reservation.** P2:92,156–158, `handoff.js:664–730`, `manager.py:365–370,431–432`. Two sheets read open, both create sessions, only one records the launch. A blueprint can already have sent its starter. Conversely a crash after recording started but before sending strands tasks in progress. Reserve atomically before creation, suppress starters, persist the session association and expose recovery for an interrupted send. |
| codex-a/O9 | factual | **Folder identity differs by machine.** D157–165, P1:108–112,170,272–273. An existing ordinary label matches a pinned folder on A. Bridge reuses it without its marker. B lacks that folder and ignores the label. Also clearing a tag in a mapped sub-project restores the inherited folder on refresh. Use shared, unambiguous folder markers and define an explicit unassigned override or disable that drop. |
| codex-a/O10 | factual | **Reports lack durable delivery coordination.** P2:165–186, `mailbox.py:43–60,113–134`. Mark done then crash before enqueue loses a report. Enqueue then crash before marking done permits duplicates. The mailbox also removes pending entries before delivery. Persist a report keyed by offer alongside completion, deduplicate on recovery, hold newly discovered restart reports, and specify what happens to held reports when a newer triage takes over. |
| codex-a/O11 | factual | **Task 3 requires Task 4.** P2:127,142,146–150, `session.py:639–645`. Task 3 must write and test real offer records. `Session.note` rejects unlisted kinds until Task 4. Move record definitions, validation and logging tests into Task 3. Also specify how the mutually dependent desks are wired (P2:60,97–103). |
| codex-a/O12 | preference | **Deliver the watched chat sooner.** ON-047:1177–1184, D405–407. Start with read-only import, local sorting, safe task prompts and the interactive agent with reviewed offers. Keep local tasks editable. Add explicit publication with uncertain-create recovery next, then field writes. Defer automatic tag creation, automatic publication and report-triggered turns until their failure cases pass. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Existing authority, launch, logging and mailbox behaviour | independent | Inspected the named source lines in O5, O8, O10 and O11. `server.py:571–574` currently sends without an origin override. |
| Failure sequences and recommended safeguards | inference | O1–O10 apply the cited plan rules to concurrent edits, alternate handoffs and interrupted operations. O12 follows the operator's stated interactive priority. |
| Vikunja implementation, version differences, permissions and API capabilities | not checked | D95–107 are assumptions for this review. No network, live probes, tests, credentials, private notes or session logs inspected. |
| Operator's requested workflow | accepted | ON-047 in `docs/notes/operator-notes.md:1145–1196`. No approval of these drafts inferred. |