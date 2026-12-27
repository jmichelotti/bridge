# Decisions taken while the Triage agent was built (ON-047, part 2)

What the [plan](2026-12-26-bridge-triage-agent.md) and its [design](../specs/2026-12-26-bridge-task-sources-and-triage-design.md) left open, or had different. The builder decided it on the way, for the operator to check: what, why, and what it costs if it is wrong. At the end the small points that were left.

## What the operator sees

- Whether the Backlog stands "By folder" or "In order" is kept in the settings, not in the page as the plan says — the page has a new address at each start of Bridge and forgets what it stored — costs a setting.
- "In order" hides the filters for type and status — it has open tasks only, and a filter set before would empty it without a word — costs two lines.
- What no triage has looked at stands there with the newest first — a triage is for the new ones — costs a comparison.
- The switch stays when all tasks that were put down are closed by now — "Not looked at yet" is still worth seeing — costs a condition.
- A box says when its chat was started but the prompt was not sent ("It waits in the message box of that chat") — it would look finished otherwise — costs a sentence.
- When what was offered is not there any more, the cursor in the sheet stands on the first choice and not on "Start & send now" — Enter would start something else than was offered — costs a key.
- The box of a finished chat says "Given to the triage to check 15:20" after a click, and "Looked at by the triage 15:20" when the agent has looked by itself; then the button stays — costs words.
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

- A chat launched from a triage chat has the relation "offer" whatever the page asks for — the service decides whose word it is, as the design says — costs a card when an agent is started from the shelf or with "Run agent…" while the triage chat is in that pane, and the operator's first words there ask for another model.
- A slash command does not end "nothing here is the operator's word" — what the triage wrote may still wait in the message box behind it — costs a card after a first `/context`, and one when an offered prompt begins with a slash itself and is sent by hand from the message box.
- When the harness does not take the prompt, the launch counts as done and says why the prompt was not sent — the chat is there and has the text — costs a sentence on the page.
- What the agent was shown in full counts as looked at, once that is all tasks of an offer — the design has "198 is done" do the same as the button, and every triage would begin with the same tasks otherwise. The review found the first version wrong: one of two tasks was enough, and the button was gone — costs a line in the list that is missing once.
- A task that was put away and not done is named in the report ("closed, but put away and not done: 209") — "Both are done" would be wrong — costs words.
- The `@@` of a diff gets no backslash, every other `@` at the beginning of a word does — reports would be hard to read, and `@@` can only name a file called `@` — costs a character in a pattern.
- The sheet of an offer begins with the mode of the last Claude chat, like the other sheets, because an offer names none — it stands there to be seen — costs a chat that starts in Plan.
- "Run in session" on a task with an open offer leaves the offer as it is — it is the operator's own act, and closing the task takes the offer away — costs an offer that stands there longer.
- A click on an offer or a check does not move the triage chat up in the sidebar — it is no activity of that chat — costs a line.

## In the code

- `TriageDesk` takes `first_line` too — the line that names a task is a setting — costs an argument.
- What was offered lies in one JSON column, what can change in columns of its own — a condition needs only those — costs a column if one ever searches by model.
- `backlog_list` gives the offers in the shape of the boxes — one drawing code for the chat and the Backlog — costs nothing.
- `Manager.totals` and `Session.state_since` are new: what a chat has cost, and since when it stands as it does — costs nothing.
- `buildReadyPromptCard` takes `onCopied` — only the box knows of the click on "Copy" — costs nothing.
- Nothing keeps two processes from bringing the database to its new version at the same moment — only one Bridge runs on a computer — costs an error at that start.
- `triageAction` takes the harnesses as a fourth argument — whether Claude Code is here stands in none of the others — costs nothing.

## After the review and the first trial

A fresh reader looked at the whole branch, gpt-6.3-astra at the agent's text ([round table](../../../round-table/2026-12-26-triage-agent-text/00-thread.md)), and real Claude chats went through twelve invented tasks, on Linux and then, with the text as it is now, on Windows. What came of it that was a decision (the round table ends with one point for the operator to rule on, O6):

- The agent's first section stands above everything else, a condition or a changed answer is no yes, and a task is read again right before it is closed. "The other way round" had once been enough to archive the other task — costs a question more.
- An operator's rule may still allow comments once and for all, and nothing else — the approved text has it so, and gpt-6.3-astra would take it out — costs a sentence.
- One yes to a merge counts for both tasks, when it was said what stays, what goes and what is written where — two yeses for one merge teach saying yes without reading — costs nothing.
- The other tools look at the source anew too, not only `look_at_tasks` — after closing a task the agent goes on with the order — costs a read per call.
- A chat that was never answered begins anew when it is resumed — Claude Code refuses to go on with a conversation it has never saved (tried), so an offered prompt that was not sent yet was stuck after a restart. This holds for every chat, not only offered ones, and Bridge's own log decides it — costs a message that was sent and never answered: the new conversation does not know it.
- A message in which Bridge has put a backslash before an `@` says so — the reports of helpers carry patches, and `\@property` looks like a mistake there — costs a sentence in such a message.
- Signs in an offered prompt that cannot be seen are taken out, and the agent is told — the operator launches what they see — costs a sign that somebody wanted, such as a zero-width space.
- "Changed" beside a task means changed since the agent has read it, not since it was put down — costs a dictionary in memory; after a restart of Bridge the second holds.
- A finished offer goes back to "Started" only when a task of it is open again and something has happened in its chat since, and nothing newer was offered for its tasks — costs a "Finished" that comes twice.
- One part of a chat that cannot be drawn shows as a line, and what comes after it is drawn — an `@` in a chat's title had cut off a triage chat for good — costs nothing.
- For the trial on Windows the chats had a home folder of their own, with a task script and a key that know only the invented tasks. So that Claude Code still found its sign-in, the test copy of Bridge there differed from the branch in one line: a chat kept `CLAUDE_CONFIG_DIR` (below) — the operator's own tasks were out of reach that way — costs a line that was tried and is not here.

## Left for later

- A box has no word for a screen reader when it changes, and the sections of the Backlog can only be ordered with the mouse, as elsewhere on the page.
- "Open chat" at an offer opens the chat that was launched, also when its work was handed on to another one.
- A prompt that Claude has taken, whose turn failed, and that the operator sends again from the history counts as their own word.
- Offers are never deleted from the Backlog's database.
- An agent of one's own that is called `triage` and has no triage tools hides the button.

Found on the way, and there before:

- A chat with Claude Code does not get `CLAUDE_CONFIG_DIR`: Bridge takes away every variable whose name begins with `CLAUDE` before it starts one. The limits and the costs in the sidebar do follow it. Where somebody has moved Claude's folder that way, their chats would come up signed out.
- With four panes in a small window little is left of each chat, and the bar of an agent can stand over the buttons of a card that asks for permission (seen on Windows). Scrolling a little shows them, and Alt+1 answers the card without them (tried).
