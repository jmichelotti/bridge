# Decisions taken while tasks came in (ON-047, part 1)

What the [plan](2026-12-26-bridge-tasks-come-in.md) and its [design](../specs/2026-12-26-bridge-task-sources-and-triage-design.md) left open, or had different. The builder decided it on the way, for the operator to check: what, why, and what it costs if it is wrong. At the end the small points that were left.

## What the operator sees

- "To sort" stays in the list while a source is connected, also when it is empty — else nothing is there to drop a task on that should be sorted anew — costs a line of the list.
- A task of a sub-project may be dropped on "To sort" and then goes back to its project; the design said that it cannot be dropped there — without it there is no gesture left once the project's own section is empty and gone. The message says where it went — costs a drop that lands elsewhere than expected.
- While several projects are at the top and none is chosen as the main one, Bridge asks for the choice, and those at the top belong to no folder just because of their name — a pinned folder called `dev` had taken all tasks of "Dev" without a word — costs a choice in Settings.
- A task from elsewhere is shown as it is meant to look, without the switch Edit/Preview — its text cannot be edited here — part 3 brings the switch back for what can.
- The launch sheet does not fill in the last folder for a task that has none yet — Enter would start the chat there and tag the task with it — costs a click.
- A chat that is started in another folder, such as a worktree, tags the task with that name, unless the checkbox in the sheet is cleared — costs a drag.
- The export of "General" leaves out tasks from elsewhere — they are not in that section — costs nothing.
- Folders beside a pinned one that have no task are not offered in the editor — "Browse" and the launch sheet reach them — costs a click. Hidden ones (`~/.nvm`) are never project folders, unless pinned — costs a click.
- A done task that was hidden and is shown again stands open until the next look — five minutes at most.
- While a task is dragged the list stands still, for 20 seconds at most — the sections would move under the mouse — costs a list that is 20 seconds old if the page never hears of the end of a drag.

## Connecting

- "Connect" also tries the tags and one single task — a key without one of these permissions would fail later, at a moment nobody expects — costs two requests, once.
- Before that it asks without the key whether it is Vikunja at all — an address copied from the browser answers with a page — costs a request, once.
- "Save" connects first when a key or address was typed and not connected yet, and a typed key stays in its field when it did not work — Vikunja shows a key only once — costs nothing.
- A missing permission is named ("The key may not read tags."), found by asking for something else after a refusal — Vikunja gives the same answer for a key that has run out — costs a request after a refusal.
- How to get a key is said by the source itself (`HELP` in `bridge/vikunja.py`) and not by the page — another source needs other words — costs a constant per source.
- Another address for the same Vikunja is another source, and tasks with a linked chat stay visible when the source is off — two addresses can be two Vikunjas, and a chat's task must not vanish — costs a few old rows to hide after a change of address.
- A kind of source that this Bridge does not know, in the settings of a newer one, counts as "off" — costs nothing.
- `tasks_connect` is answered whenever it is done, all other requests of a page one after another as before — a source that does not answer would hold up the page for 15 seconds — costs a set of names in `server.py`.
- A new request `tasks_known` tells the address and whether there is a key, never the key — Settings has to show it while the source is off, and to know of a key that was pasted into the file by hand — costs an op.

## Keeping both sides alike

- Vikunja wins without a word when both sides sorted the same task, as the design says — costs a drag.
- When both computers sort into a new folder in the same moment, the tag is there twice; the older one counts, and both sides agree — costs an unused tag in Vikunja.
- A tag that is set again by hand right after a change without an answer is overwritten once more — it needs a lost answer and a second sorting within the same minutes, and part 3 has the rules for it — costs a drag.
- After a silence or a refusal, sending or looking at one task is a full look — everything can have changed meanwhile — costs three requests.
- "Refused" stands for everything that only the operator can change (a missing permission to read, more than 1,000 tasks), "silent" only for no answer — the page can then say since when — costs a wording.
- A refusal of a request that only reads counts as a failed look, not as "this change is not taken" — costs a wording.
- What was last agreed on holds place, tags, column and age, not title and text — both are in the item, and a text can have 200 KB — part 3 adds them.
- An old Backlog in which one key of a source stands twice (nothing in Bridge ever wrote one) keeps the first and loses the key of the others — else Bridge would not start — costs an unused field, and the copy of the old file has it.

## Texts of strangers

- Vikunja's Markdown is put into readable form when it comes in (`&lt;`, and `\_` in addresses), outside code — the page and a chat read it — part 3 has to write `<` as `&lt;` again on the way back.
- Every `@` at the beginning of a word gets a backslash in the quotation, also in a quoted code block (`@app.get`) — Claude Code reads the file it names, and which of them name one cannot be told from the text — costs a visible backslash.
- Text pasted from "Copy .md" and a title dragged into a message count as the operator's words — it is their own act, as with any pasted text — costs nothing new.
- `file://` links in a text open a local file on a click — older than this, programs are refused, and it takes a click — costs a file opened by mistake.
- Texts made to be slow (rising runs of backticks, 20,000 blank lines in a project's description) cost seconds per look — nobody but the operator and their bots writes there — costs a slow look.

## In the code

- `FolderNames.scan()`: only looking beside the pinned folders waits for a disk, so a look calls it in a thread — costs one more name.
- `TaskSource` has `address` (kept with the key, shown by the page) and `greet()` — costs a line each per source.
- `TaskSync.sort()` takes the folder itself as an optional third argument — two folders can have one name, and the launch sheet may name one that is not pinned — costs nothing.
- `outside` also has "main" (the task lies in the main project) — the editor says "To sort" or the project's name for "no folder" — costs a field.
- Each contract test signs up an owner of its own — labels are shared between an owner and their bots, and a Vikunja in use lets nobody sign up, so the tests cannot touch it — costs nothing.
- The service's tests for tasks are in a file of their own, `tests/test_server_tasks.py` — costs nothing.
- The wording in `AGENTS.md` was taken from the design for part 1, on the operator's yes to it — costs an edit.
- The reading of Claude's logs for the usage figures stops when Bridge closes (a commit of its own, ON-044) — it is no part of this work, but it kept a closed Bridge alive for 20 seconds on the Windows PC and made a window test fail there in two of three full runs — costs nothing: the next start goes on where it stopped.

## Fixed since (ON-048)

These were left for later here, and are fixed with a test each:

- A drop beside a task that had gone meanwhile was refused, and had moved the task all the same. Now it goes into that folder, at the end.
- While the source was silent or refused the key, every save of any item asked it in full again, twice a second while the operator wrote. Now only a save of something that has to be sent does.
- The first list after a start waited for the disk, and a drive that cannot be reached held up the whole service. Only the look itself waits for it now, in a thread. Bridge also looks as soon as a folder is pinned.
- The folders of this computer were worked out anew for each task of a sub-project. With 90 such tasks a look held up everything else for 71 ms, and now for 10.
- An unexpected failure in a look was only logged. Now the head says so, and since when.
- A refusal by a source that was replaced meanwhile was noted at the task under the new one.
- When Vikunja answered one task with an error 500 again and again, those behind it waited too. Now only that one does: nothing is concluded for it, and the others are read and sent.
- A text with thousands of nested quotations could not be shown (5,000 of them are 10 KB, and stopped the page's drawing). The page nests 20 deep now and shows the rest as it is written.

## Decided with ON-048

- What lies in a project that is left out is out of sight also when a chat has worked on it — the operator wants it "not at all" — costs a chat whose task is not in the Backlog. Only with the whole source turned off do tasks with a chat show, as before.
- Bridge asks and sends nothing for such tasks, and keeps what it knew of them — they come back as they were — costs a task that is finished there and moved back out: it shows again only when it is opened again or its project is.
- The order of the sections lies in `settings.json` and not in the page — the page has a new address at each start and forgets what it keeps itself — costs a setting.
- Once the operator has moved a section, another order of the sidebar no longer changes the Backlog — they asked for two orders — costs a drag.
- While a section is dragged only the heads show — with 40 tasks in a section the others are out of reach otherwise — costs a list that jumps for that moment.
- On Linux the page hears less of a drag than on Windows, so a row or section takes what is dragged as soon as it comes in — before, a drop could be lost, a task's too — costs nothing.

## Left for later

- The page of Vikunja shows a number of its own for a task in each project (#2), Bridge the one that is in its address (#198). That stays: `vk.py`, the prompts and the address go by it.
