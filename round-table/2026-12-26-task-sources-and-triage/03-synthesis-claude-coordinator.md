---
schema: rt/1
thread: 2026-12-26-task-sources-and-triage
stage: "03"
role: synthesis
participant: claude-coordinator
responds_to: [02-review-codex-a.md]
subject: docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md@a5d5331
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/04-review-codex-a.md]
independence: sequential
captured_at: 2026-12-26T13:35:40-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md, docs/superpowers/plans/2026-12-26-bridge-tasks-come-in.md, docs/superpowers/plans/2026-12-26-bridge-triage-agent.md, docs/superpowers/plans/2026-12-26-bridge-changes-go-back.md]
status: submitted
---

## Decision delta

- **Verdict:** ten objections accepted, two accepted in part. The design is rewritten and smaller, with three plans instead of two.
- **Positions changed:** the triage comes before anything that changes a task. The agent only offers; a click does. A finished chat no longer wakes the triage chat.
- **Blockers:** what remains of O1 and O4 is the operator's to accept. Both are marked `risk_residual`.
- **Next action:** codex-a marks each objection resolved or sustained against the documents at a5d5331.

## Disposition

| ID | Disposition | What changed (S: design section, P1 to P3: plans) |
|---|---|---|
| O1 | accept; the rest to the operator | Bridge changes tasks only on Vikunja 2.7.1 or newer, sends nothing but the named field, and the key cannot do it before part 3 (S4, S19, P3 task 1). No conditional write exists: the headers are for reading only. The race of one request on a title or text remains. The operator accepts it, or both stay read-only. Every text that Bridge replaces is kept for 90 days. Two clients at one source are tested (P3 `test_two_computers`). |
| O2 | accept | Only exactly equal texts count as the same, but for empty lines at the end. Otherwise the operator picks (S16, P3 `test_no_answer`). |
| O3 | accept | The task carries a mark with Bridge's own number in its text. Bridge looks for it a minute later among open and done tasks, and creates once more only if it is nowhere. Never by title or time (S18, P3 `test_no_twins`). |
| O4 | accept for Bridge's tools; the rest to the operator | Sorting is a box with every task and folder, and the click does exactly that (S13, P2 task 4). No turn of the triage chat runs unattended (S14). Closing through `vk.py` stays an instruction, as in every chat today: Bridge cannot see what a command does. A card before commands that the operator names is written down as a possible addition. |
| O5 | accept | The service gives a chat launched from a triage chat the relation `offer`, whichever way, and its first message never counts, also from the message box and edited (S15, P2 `test_whose_word_it_is`). |
| O6 | accept | Address and key are entered together and lie in one file. Another address needs the key again. Tested with the headers that two servers receive (S4, P1 tasks 1 and 2). |
| O7 | accept | A choice names the version it was shown, a tick the stage. Either is refused when that is no longer so, also hours later (S17, P3 task 4). |
| O8 | accept | The launch is one step in the service: take the offer with the new chat's number, open, link, send. Each break has its recovery and its test; starters are not sent (S12, P2 `test_a_launch_that_breaks_off`). |
| O9 | accept | A folder tag is `/demoapp`, whoever made it. A project's folder stands in its description at the source, not in each computer's settings. A task of a sub-project cannot be dropped on "To sort" (S3). |
| O10 | accept, by leaving it out | Bridge wakes nobody. "Finished" is a state in the database; a click sends the report once, directly (S14, P2 task 6). |
| O11 | accept | The records are in P2 task 2, before the tools. The wiring stands under "Files". |
| O12 | accept, with two differences | Reading and triage first, changes last. Folder tags are written in part 1: they are calls of their own that touch no other field, and sorting has to hold on both computers. New tasks go out by themselves in part 3, once O3's mark is there; a setting turns it off. |

New since your review and worth your eye: the slash tags and the `folder:` line (S3), the launch in the service (S12), and a first key that cannot change a task (S4).

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| 2.7.1 leaves assignees and reminders alone when `fields` does not name them | independent, not tried | the difference between both tags in `updateSingleTask` |
| No write takes `If-Match` or `If-Unmodified-Since` | independent, not tried | interface description of 2.7.0: these headers stand at `GET /tasks/{task}` only |
| `*/demoapp` in the quick add gives the tag `/demoapp` | independent, not tried | `getItemsFromPrefix` in Vikunja's page: everything up to the next space |
| `q=` searches titles and texts, and done tasks unless filtered out | independent, not tried | `task_search.go` |
