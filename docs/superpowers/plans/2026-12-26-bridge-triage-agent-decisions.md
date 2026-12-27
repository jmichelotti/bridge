# Decisions taken while the Triage agent was built (ON-047, part 2)

What the [plan](2026-12-26-bridge-triage-agent.md) and its [design](../specs/2026-12-26-bridge-task-sources-and-triage-design.md) left open, or had different. The builder decided it on the way, for the operator to check: what, why, and what it costs if it is wrong. At the end the small points that were left.

## What the operator sees

- Whether the Backlog stands "By folder" or "In order" is kept in the settings, not in the page as the plan says — the page has a new address at each start of Bridge and forgets what it stored — costs a setting.
- "In order" hides the filters for type and status — it has open tasks only, and a filter set before would empty it without a word — costs two lines.
- What no triage has looked at stands there with the newest first — a triage is for the new ones — costs a comparison.
- The switch stays when all tasks that were put down are closed by now — "Not looked at yet" is still worth seeing — costs a condition.
- A box says when its chat was started but the prompt was not sent ("It waits in the message box of that chat") — it would look finished otherwise — costs a sentence.
- When what was offered is not there any more, the cursor in the sheet stands on the first choice and not on "Start & send now" — Enter would start something else than was offered — costs a key.
- The box of a finished chat says "Given to the triage to check 15:20" — it can be another triage chat than the one with the box — costs words.
- A chat counts as at work also while a command or a helper of it goes on beside its turn, like in the sidebar — costs a "Finished" that comes later.
- An open triage chat opens on a click also when no folder was ever saved for it, for example one started from the agents' shelf — costs nothing.
- When the model that was chosen for the triage is gone, the button opens the sheet instead of taking another one — costs a click.
- The operator's own version of the agent is the one named `triage` in their library, else any agent there with these tools — with several, the first by name — costs nothing.
- The Backlog's list is drawn anew only when an offer with a button comes or goes — copying a prompt drew all rows anew, and a click in that moment was lost — costs nothing.

## What the agent gets

- `look_at_tasks` looks at the source anew when the last look is older than 5 seconds, and waits 10 seconds at most — the agent closes tasks with the operator's script, and would see them open for up to five minutes — costs one more read per call.
- The line of a task also has its priority when that is high or urgent — the order depends on it — costs a word.
- In what the agent reads, the list "Needs you" is called "Needs the operator" — "you" would be the agent — costs a label.
- The words beside a task have at most 300 characters, like the reasons — the plan names no limit — costs a number.
- While no main project can be told, the first look has Bridge's own tasks only, says why, and counts the others — costs one more call.
- Every list keeps the order it was given, not only "Do next" — costs nothing.
- `offer_sorting` leaves out tasks that stand there already and says so, instead of refusing all of them — costs words.
- Bridge's own tasks can be sorted only into folders of this computer — they lie in this computer's Backlog alone — costs a refusal.
- `helper_result` has no `changes` in such a chat — that is about work that was handed out, and a triage hands out none — costs an argument.
- For an offered chat, the sentences that would send the agent to the operator ("ask which one they mean") are left out — it is the one that chooses, and it gives its reason — costs words.
- An unknown word under `bridge_tools` in a repository's agent is no error — like any word there, it gives no tools — costs a typo that nobody sees.

## From the offer to the check

- A chat launched from a triage chat has the relation "offer" whatever the page asks for — the service decides whose word it is, as the design says — costs a card more in a way of opening chats that does not exist yet.
- A slash command does not end "nothing here is the operator's word" — what the triage wrote may still wait in the message box behind it — costs a card after a first `/context`.
- When the harness does not take the prompt, the launch counts as done and says why the prompt was not sent — the chat is there and has the text — costs a sentence on the page.
- A finished task that the agent has looked at in full counts as looked at, as after "Have it checked" — the design has "198 is done" do the same as the button, and every triage would begin with the same tasks otherwise — costs three lines to take out.
- A task that was put away and not done is named in the report ("closed, but put away and not done: 209") — "Both are done" would be wrong — costs words.
- The `@@` of a diff gets no backslash, every other `@` at the beginning of a word does — reports would be hard to read, and `@@` can only name a file called `@` — costs a character in a pattern.
- A click on an offer or a check does not move the triage chat up in the sidebar — it is no activity of that chat — costs a line.

## In the code

- `TriageDesk` takes `first_line` too — the line that names a task is a setting — costs an argument.
- What was offered lies in one JSON column, what can change in columns of its own — a condition needs only those — costs a column if one ever searches by model.
- `backlog_list` gives the offers in the shape of the boxes — one drawing code for the chat and the Backlog — costs nothing.
- `Manager.totals` and `Session.state_since` are new: what a chat has cost, and since when it stands as it does — costs nothing.
- `buildReadyPromptCard` takes `onCopied` — only the box knows of the click on "Copy" — costs nothing.
- `triageAction` takes the harnesses as a fourth argument — whether Claude Code is here stands in none of the others — costs nothing.
