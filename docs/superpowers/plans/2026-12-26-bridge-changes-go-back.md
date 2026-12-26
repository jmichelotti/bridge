# Changes go back, part 3 of ON-047: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** draft in the round table. It begins after parts 1 and 2, when the operator's Vikunja runs 2.7.1 or newer, and after they have accepted what remains of the risk in section 19 of the design.

**Goal:** Title, text, priority and "done" of a task can be changed in the Backlog and go back to its source, and a task made in the Backlog appears there.

**Architecture:** part 1's `TaskSync` compares every field the way it compares the folder, with one more answer: the operator picks. A new task carries a mark in its text, by which it is found again. The source says what it takes; an older Vikunja takes only folders, as before.

**Tech Stack:** as part 1; no new dependency.

**Spec:** `docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md`, part 3 (sections 16 to 19).

## Global Constraints

- All of part 1's. The only new calls: `GET /info`, `PUT /tasks/bulk` with exactly one task and named fields out of `title`, `description`, `priority`, `done`, and `POST /projects/{id}/tasks`. Never `PUT` or `PATCH` on `/tasks/{id}`, never a delete, a comment, an assignee, a column or another project.
- A change is made only on Vikunja 2.7.1 or newer. Nothing but the named fields stands in `values`.
- Two texts are the same only if they are exactly the same, but for empty lines at the end.
- Exact values: 15 s of rest for title and text, the rest at once; 60 s before Bridge looks for a task whose creation got no answer; 200 changes in 600 s; replaced texts are kept for 90 days.
- A choice or a tick counts only for the version or the stage that the page has shown.

## Review Focus

1. **The operator types while a newer text arrives**, from the phone or from the other computer: neither is written over. Task 4, `test_a_save_from_an_older_text_becomes_a_choice`.
2. **Both computers have a change to the same task when Vikunja comes back.** Task 2, `test_two_computers`.
3. **The computer sleeps in the middle of a write**, or Bridge is killed: the write counts as unanswered, and nothing is sent twice or lost. Task 2, `test_no_answer`, Task 3, `test_no_twins`.
4. **A text that Markdown changes on its way:** nested lists, tables, a picture, a line that begins with `>`, trailing blanks, `@name`. It comes back as Vikunja writes it, and is not sent again and again. Task 1, `test_what_markdown_keeps`, Task 2, `test_it_comes_to_rest`.
5. **Many at once:** forty titles changed while offline, a brain dump split into thirty tasks. They go out one after the other, the page stays quick, and one that is refused holds up no other. Task 2, `test_changes_wait_and_go_out_once`.

---

### Task 1: Vikunja takes changes

**Files:** Modify `bridge/tasksource.py`, `bridge/vikunja.py`, `tests/vikunja_double.py`, `tests/test_vikunja.py`.

**Interfaces — produces:** `Task.text_keeps: bool = True` (false when its text holds formatting that Markdown loses); in `TaskSource`: `why_not: str` ("" or why it takes less than it could), and

```python
    async def change(self, task: Task, fields: dict[str, Any]) -> Task: ...     # of "title", "text", "priority", "done"; as it is afterwards
    async def create(self, place: str, mark: str, title: str, text: str, priority: str | None) -> Task: ...    # the mark becomes the last line of the text
    async def find(self, mark: str) -> Task | None: ...                          # among open and done tasks
```

`Vikunja.takes` is `{"folder"}` until `GET /info` has told a version of 2.7.1 or newer, then also `"title", "text", "priority", "done", "new"`. `keeps_in_markdown(html: str) -> bool`. The double knows both versions: `Double(version="v2.7.1")`, with 2.7.0's habit of deleting reminders and assignees.

- [ ] **Step 1: Write the tests that run against both** (the key now also has "tasks: create, update bulk"):

```python
async def test_a_change_touches_only_its_field(there):
    full = await there.owner.full_task()
    for fields in ({"title": "New"}, {"text": "New *text*"}, {"priority": "low"}, {"priority": None}):
        before = await there.owner.raw(full)
        await there.vikunja.change(await there.vikunja.task(full), fields)
        after = await there.owner.raw(full)
        assert {k for k in before if before[k] != after[k]} - {"updated"} == {{"text": "description"}.get(name, name) for name in fields}

async def test_done_and_open_again(there): ...       # done=True: the board's done column, not among open_tasks; done=False: open again; reminders and assignees as they were
async def test_a_repeating_task_opens_again(there): ...    # repeat_after=86400: change(done=True) gives a Task with done False
async def test_create_and_find(there): ...           # the text comes back with the mark as its last line; find(mark) gives it, also when it is done, and None for another mark; two marks that begin alike are told apart
async def test_what_markdown_keeps(there): ...       # for each: written as HTML, read as Markdown, written back by change(text=…), read as HTML: the same. Paragraphs, bold, italic, strike,
                                                     # code, a block of code, links, lists in lists, ticks, quotes, headings, a line, a picture, a plain table. text_keeps is True for them
async def test_what_markdown_loses(there): ...       # <u>, a colour, a highlighted word, a picture with a width, a mention, a table with merged cells: text_keeps is False
```

- [ ] **Step 2: Write the tests that need the double only:** at 2.7.0 `takes` is `{"folder"}`, `why_not == "Bridge changes tasks from Vikunja 2.7.1 on. This is 2.7.0."`, and `change` and `create` raise `NotAllowed` without a request; an unknown version (`"unstable"`) counts as too old; a 401 for a change after a read that worked is `NotAllowed("The key may not change tasks.")` or `"… make tasks."`; the body of `PUT /tasks/bulk` has one id, the named fields and nothing else in `values`.
- [ ] **Step 3:** They fail. **Step 4: Implement.** `open_tasks` asks for the list a second time with `format=html` for `text_keeps`; `keeps_in_markdown` walks it with `html.parser` and says yes only to a fixed list of tags with their attributes; anything else is no. **Step 5:** They pass against the double.
- [ ] **Step 6 (Gate: a throwaway Vikunja 2.7.1 on this computer):** the same tests against it, as in part 1. Every line of the design marked (T) about writing is proven here. **If one is not true: stop, write it down, tell the operator.**
- [ ] **Step 7:** Commit "Change tasks in Vikunja, field by field (ON-047)".

### Task 2: Compare every field, and send

**Files:** Modify `bridge/tasksync.py`, `tests/test_tasksync.py`.

**Interfaces — produces:** `judge(here, there, agreed, *, goes_back: bool, picks: bool = False)` with the new answer `"pick"`; `REST_SECONDS = 15.0`, `FUSE = (200, 600.0)`; state kind `"stopped"`; in `external_meta`: `agreed` for every field, `pick` (fields the operator has to decide); in `outside`: `pick` (`{field: the version there}`), `fixed` as the source's `takes` and `text_keeps` say, with `why_fixed`; `class Replaced(path)` with `keep(item: dict, field: str, side: "here" | "there", text: str, now: float)`, which writes `replaced.jsonl` and drops lines older than 90 days when Bridge starts.

- [ ] **Step 1: Write the failing tests**

```python
def test_judge_with_a_choice():
    for here, there, h, t in itertools.product("abc", "abc", "abc", "abc"):
        said = judge(here, there, (h, t), goes_back=True, picks=True)
        assert (said == "pick") == (here != h and there != t and here != there)
        if here == h: assert said in ("same", "take")
        if here != h and there == t: assert said == ("send" if here != there else "same")
```

  - `test_only_what_changed_is_sent`: for each field one call with that field; title and text not before 15 s of rest, and not while the operator goes on typing; the others at once.
  - `test_it_is_read_again_before_a_write`: the task changes there after the look: another field: it is taken and ours is sent; the same title: nothing is sent, `pick == {"title": …}`.
  - `test_both_changed`: both versions in `outside()`, nothing is sent or taken for this field by five more looks, while the other fields still are.
  - `test_two_computers`: two `TaskSync` on two databases and one `Shelf`: both change the title while it is silent; it comes back; one goes out, the other gets a choice, whichever is first. The same with a text; with a priority the second one takes the first one's.
  - `test_no_answer`: a write arrives, its answer does not: exactly the same text there: agreed; `x > 5` there and `x < 5` here: a choice; written a little differently by the source: a choice too.
  - `test_it_comes_to_rest`: a source that writes every text a little differently: one write, then none in ten looks.
  - `test_changes_wait_and_go_out_once`: forty changes while the source is silent, some to the same title: afterwards each field is written once, with its last value; one of them is refused for good and the others go out.
  - `test_what_is_replaced_is_kept`: taken from there: the text that was here; sent from here: the text that was there right before; both stand in `replaced.jsonl` with time, number and field; after 90 days they are gone.
  - `test_the_fuse` (patched to 5): six items with a changed priority: five writes, state "stopped", `said == "Bridge has sent 5 changes in ten minutes and has stopped. Click to go on."`; `retry()` lets the last one go.
  - `test_an_older_vikunja`: `takes` is `{"folder"}`: title and the rest are `fixed` with `why_not`; a change made before (the source was newer) waits.
- [ ] **Step 2:** They fail. **Step 3: Implement. Step 4:** `uv run pytest -q tests/test_tasksync.py`. **Step 5:** Commit "Compare every field and send what changed (ON-047)".

### Task 3: Tasks made in Bridge

**Files:** Modify `bridge/tasksync.py`, `bridge/backlog.py`, `tests/test_tasksync.py`, `tests/test_backlog.py`.

**Interfaces — produces**, in `TaskSync`: `made_here(item_ids: Iterable[str]) -> None` (tasks just made in the Backlog; they go there if `send_new` says so), `hand_over(item_id: str) -> dict` ("Send to Vikunja": it becomes a task there); in `external_meta`: `born` ("here" or "there"), `send`, `making` (when Bridge began to create it); `mark_of(item_id: str, computer: str, now: float) -> str` = `created: Bridge @ <computer>, 2026-12-26 14:05, b-<item id>`; `shown_source` keeps items that were born here.

- [ ] **Step 1: Write the failing tests**
  - `test_a_new_task_goes_there`: into the main project, with its folder as tag in a second call; "Untitled task" waits for a name; one that is archived before does not go; brain dumps and notes stay; `hand_over` makes a task of a note and sends it; a brain dump that is turned into a task by hand stays here until `hand_over`; without `send_new` only `hand_over` sends; without a main project the item says `Choose the main project in Settings.`
  - `test_no_twins`: the creation arrives, its answer does not. After 60 s Bridge asks `find` for the mark: an open task, one that was closed meanwhile and one whose title was changed meanwhile are all linked, and no look in between has made a second item of it. It had not arrived: it is created once more. A task of the same title that somebody made on the phone is a task of its own. Bridge killed in between (a new `TaskSync` on the same file): the same.
  - `test_the_mark_stays_there`: here the text is what the operator has typed; the mark is no change to send back.
  - `test_turned_off_what_was_made_here_stays`.
- [ ] **Step 2:** They fail. **Step 3: Implement. Step 4:** the two files. **Step 5:** Commit "Send tasks made in the Backlog to their source (ON-047)".

### Task 4: In the service

**Files:** Modify `bridge/server.py`, `bridge/paths.py` (`task_source.send_new`, true), `bridge/tasksync.py`, `tests/test_server.py`, `tests/test_paths.py`.

**Interfaces — produces:** `TaskSync.saved(item_id, patch, was) -> dict`, `picked(item_id, field, keep: "mine" | "theirs", seen: str) -> dict`, `ticked(item_id, done: bool, stage: str) -> dict`; ops `tasks_send {item_id}`, `tasks_pick {item_id, field, keep, seen}`; `backlog_update` takes `was` (title and body that the page had loaded) and `stage` (with a changed "done"); `backlog_create` and `backlog_extract_tasks` tell `made_here`.

- [ ] **Step 1: Write the failing tests** (with the double, over the WebSocket):
  - `test_a_save_from_an_older_text_becomes_a_choice`: the item's text is taken from the source after the page has loaded it; the page saves with the older one in `was`: `outside["pick"]` has both versions, and nothing is written over at either side. The same save without a newer text is an ordinary one.
  - `test_a_choice_for_an_older_version`: `tasks_pick` with a `seen` that is not the version there any more: refused with `It has changed again.`, nothing is sent, and `outside` has the newer one. For "mine" and for "theirs".
  - `test_a_tick_for_an_older_stage`: ticked with stage "" while the double is silent; meanwhile the task goes to "Doing": the tick is not sent, `outside["pick"]` has `done`, and only a new tick with stage "Doing" goes out.
  - `test_the_changes_reach_the_source`: status, title, body, priority, a new task, tasks split off from a brain dump.
- [ ] **Step 2:** They fail. **Step 3: Implement. Step 4:** the named files; then Windows. **Step 5:** Commit "Take changes to tasks from the page (ON-047)".

### Task 5: The page

**Files:** Modify `bridge/gui/js/tasks.js`, `backlog.js`, `settings.js`, `bridge/gui/index.html`, `style.css`, `tests/test_gui_tasks.py`.

- [ ] **Step 1: Write the failing tests** (Node): the words of the strip for one field and for two; what the tick asks: `Task 198 is in the column "Doing", so a chat may be at work on it. Mark it done?`; `patch()` has `send_new`; the folder of "+ New Task" with and without a source, with and without a selection.
- [ ] **Step 2:** They fail. **Step 3: Implement:**
  - While `pick` has a field: a strip above the text with "Changed here and in Vikunja", both versions side by side (theirs drawn with `renderMarkdown`), and "Keep mine" and "Take Vikunja's", which send the version that is on the screen.
  - `flushPendingSave` sends `was`. When the loaded item changes underneath and nothing is unsaved, the editor shows the new text, also while the cursor is in it, and the cursor stays where it was if the text before it is the same.
  - The tick works, with the question above. "Send to Vikunja" on what is only here. "+ New Task" without a selection makes one without a folder once a source is on. Settings: "Send new tasks there by themselves", and the two further permissions in the help text.
- [ ] **Step 4:** `uv run pytest -q tests/test_gui_tasks.py tests/test_gui_layout.py`. **Step 5:** Commit "Change tasks from elsewhere in the Backlog (ON-047)".

### Task 6: In the real window

- [ ] **Step 1:** In `tests/e2e/test_tasks.py`, with the double: a title typed slowly arrives once; a tick arrives at once; a text changed at both sides shows the strip, each button does what it says, and a click after a third version came in changes nothing; the double stops, three changes, it starts: they arrive once; a new task arrives with its mark and its tag.
- [ ] **Step 2:** `uv run pytest -q -m e2e tests/e2e/test_tasks.py` on both systems. **Step 3:** Commit "Try changes to tasks in the real window (ON-047)".

### Task 7: The rule, the README, the review

- [ ] **Step 1:** `AGENTS.md`: what part 3 adds to the rule (only with the operator's yes to that text). `README.md`: what goes back, the version, the permissions, `replaced.jsonl`.
- [ ] **Step 2:** The whole suite on both systems, `-m e2e` too, once. **Step 3:** One fresh reviewer over the branch, with the design, this plan and the Review Focus. **Step 4:** Commit. Tick the plan.

### Task 8 (Gate): Live

Each step only with the operator's yes to it.

- [ ] **Step 1:** Both computers, copies of Bridge as in part 1, against the throwaway Vikunja 2.7.1: the rows of part 3 in the design's table.
- [ ] **Step 2:** The operator's Vikunja, with the new key: one test task made in Bridge, tagged, its title and text changed at both sides, finished. A second one that `vk.py create` has made and to which the operator has given a reminder and an assignee: its title is changed in Bridge, and both are still there.
- [ ] **Step 3:** A report to the operator, who tries it and says whether part 3 is merged.
