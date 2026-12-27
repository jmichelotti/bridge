# Bridge: models calling each other, and a live view of it (ON-039)

Date: 2026-12-23. Status: **approved by the operator on 2026-12-23; the first two steps, "Ask" and "See", are built** (`docs/superpowers/plans/2026-12-23-bridge-helpers-ask.md`, `docs/superpowers/plans/2026-12-23-bridge-deck.md`; what the real harnesses did with the first is under "The first step, live", what
the second looks like now under "The deck, as built"). It went through three review rounds with GPT 6.3 Astra (`round-table/2026-12-23-helpers-and-live-view-design/`). What changed after the third (codex-a's own
wording for O4, O11 and O13, the operator's decisions, looks, and drawing without the graphics chip) was not reviewed again. A fresh agent then read it as the one who has to build it; what came of that is under "Calls made
after the reviews".
It follows the Stage 1 design's adapter boundary and uses the seams the Stage 2 design left for Stages 3 and 4. It covers both.

## Intent

The operator wants any model in Bridge to be able to call any other, asked for in plain words in a normal chat: "ask GLM 5.3 medium what it thinks
about X through Vibe", or "use DeepSeek V4.1 Flash through opencode to do all the work in this session for you, you just do the high level
brainstorming and planning". The reason is to spend Claude on planning and checking, and let cheaper models do the bulk.

They also want a picture of everything going on in Bridge: who is working in which folder, who needs them, who is done, and who is passing work to
whom. A 3D starship bridge is the ambition, with a lighter 2D version and a toggle.

**Words used here.** The *lead* is the chat that asks. A *helper* is the session it asks. A *hand-over* goes from lead to helper; a *report* comes back.
"You" is the operator.

**Would make it a failure:** a helper you did not ask for or allow; a helper doing more than the chat that called it may do; Claude spending as much on
handing over and checking as it saves; a lead that hangs or loops; a display that shows "done" while something is still working; or a display that makes
Bridge heavy again (ON-035).

## Decided by the operator (2026-12-23, ON-039)

1. The first version works in chats run in Bridge. It need not work in a plain terminal.
2. A helper starts without a card when the operator asked for it in their own words, in the first prompt or later. Otherwise there is one card the first
   time, and then it is allowed for the rest of the chat.
3. The display is an overview of the whole app, not only of helpers: every running chat is an agent, in the section of its folder. Round tables are one
   case of agents passing work. The inspiration is "factory" worlds and a starship's bridge.
4. To start with, it looks like the combined mockup: the design session's deck with a robot crew after codex-a's. It must be possible to swap the look later: other figures than the robots, another ship, and pictures seen from
   above that the operator owns.
5. A request in their own words counts for the rest of the chat.
6. The first version includes web research.

The rest of this document is the coordinator's proposal.

## Work: the smaller version (2026-12-24)

Status: **approved by the operator on 2026-12-24, together with its plan** (`docs/superpowers/plans/2026-12-24-bridge-helpers-work.md`). **Built the same day**, tried with the real harnesses, and measured again as built (2026-12-25, both below). It replaces what Part A says about the later step wherever the two differ. What was measured before is under "Measured (2026-12-24)".

**What it is for.** Claude hands coding work that does not need it to a cheaper model, and spends little on doing so. Measured on one task, four times: a third of the usage or less, all 161 tests of the original change passed three times and all but one the fourth time, more mistakes in rare cases than in Claude's own code, two to two and a half times as long. Measured again as built, on a second and smaller task: half of the usage, all original tests passed, again weaker in rare cases, and two and a half to almost five times as long.
It suits work that is clearly described and can be tested. It is not for research, where it saved next to nothing, nor for delicate code.

**Decided by the operator on 2026-12-24:**

1. Only this: Claude chats hand coding work to models through opencode. Other chats as the one that asks come later, because they save no Claude usage.
2. Bridge itself tells Claude the cheap way to hand over. You only say "use DeepSeek for this".
3. Claude may also decide by itself that something does not need it, once you turn on a setting for new chats. It is off until then. Your own words always win.
4. What reaches beyond the folder is refused, without a card, and the worker goes on without it. Claude does that part itself under its own rules, or asks you. You know that Bridge judges a command by its text: that stops accidents, and is no wall.
5. A second model can review the changes before Claude gets them. It is an option, off until you turn it on or ask for it.

### How it goes

1. You write "use DeepSeek V4.1 Flash through opencode to do the coding work in this chat", or the setting is on. The chat's header says "Coding work goes to DeepSeek V4.1 Flash, high", with a button that ends it.
2. For a piece of work Claude calls `give_work` with a brief and the command that proves it, says in a sentence what is under way, and ends its turn. It has not read the code. The sidebar says "Waiting for DeepSeek V4.1 Flash", and you can go on talking to Claude. On the Deck the worker sits beside Claude, with what it is doing.
3. The worker reads, edits and runs commands in the same folder. It has no web, no tool servers, no agents of its own. It may not stage, commit or push.
4. When it stops, Bridge sees to the simple things without Claude. Without a report the worker is told to go on. The command that proves the work has to be the last thing it did, and to pass; while it fails, the worker is sent back, up to three times. If you chose a reviewer, that model then reads the changes, and the worker deals with its points before Claude hears of the work.
5. Bridge gives Claude the report as a message, as soon as the chat is idle: what Bridge saw (files, lines, whether the command passed, what was refused), the worker's report, and the exact changes to the code. Changed tests are only listed. Claude judges it in one look, sends back what is wrong, or commits as you asked.
6. The next piece goes to the same worker, which still knows the project. Its program does not run in between.

### What is different from the text below

| Below | Now |
|---|---|
| every harness can ask, and every harness that can be held to the limits can help | only Claude asks, only opencode works |
| a helper gets its lead's row of the table of modes | work can be given only by a chat in `auto`. A chat that asks you before it runs a command cannot have a worker that does not |
| what a harness asks about opens a card | Bridge answers by its own rule (`bridge/worker_rules.py`) and never asks you |
| a helper starts only when no other chat is at work in the folder | one worker at a time in a repository. Your other chats are not held up, as they are not today; the report says when one was at work there meanwhile |
| Interrupt ends a chat's helpers | it ends a question's helper. A worker goes on, because you may only be stopping a side talk. **Stop** on its card or on the chat ends it |
| after ten turns that reports started, Bridge holds the next | after fifty, so that a long plan gets through a night |
| the lead is told to check the record first | it gets the changes with the report. That spares it a step in a long chat |

### Ways that were weighed

1. **Work as a third kind of helper, with reports as messages (chosen).** Permission, limits, records, cards and the deck are there already. Claude's turn ends, so nothing waits for a call, and you can talk to it meanwhile. Tried in a scratch chat, also after `/compact`: a small piece cost Claude about 9 cents in all.
2. **Claude waits in the call,** as for a question. Less to build, but the chat is blocked for 10 to 20 minutes, and Claude has to ask again every 4.5 minutes.
3. **A copy of the repository for each worker.** Several could work at once, and nothing gets mixed up. But each copy has to be set up (environment, packages, `.env`), does not have what you have not committed yet, and has to be merged. Possible later, on the same parts.
4. **No building: Claude's own Haiku subagent.** Works today. It saved 40% instead of 65%, and its code was graded lowest but for GLM's.

### Limits of a worker

- **Tools:** `read`, `grep`, `glob`, `list`, `edit`, `write`, `bash`, `todowrite`, by a closed list that is checked before the brief goes out, as for the other helpers. No web, skills, agents or tool servers. `.env` files can be neither read nor written, and `.git` cannot be written. Where a `.env` file lies in the repository, opencode's own search by content is off, and the worker may search with `rg` only if it leaves those files out.
- **Commands:** opencode asks Bridge before each one. Refused are: git that does more than look; other shells; programs that reach beyond the PC, start other agents or end programs; the network; installing packages; deleting folders or many files at once, or by a script; `.env` files and a listing of the whole
  environment; anything in `.git`; and any path out of the repository. A prototype, replayed on the 390 commands of nine real pieces of work, refused 13 of them, none to four each. Ten were harmless: text in a script that looked like a command or a path, and two looks at the environment. Three were right: `git stash` and `git checkout -- file` with
  uncommitted work about, and a look into a neighbouring folder. It caught all of the 12 risky ones from the probe (`docs/spikes/helpers/worker_rule.py`).
- **Your own rules in opencode's configuration** cannot widen a helper: Bridge's come after them, on the agent, and `opencode debug agent` has to print exactly those before the brief goes out. What yours forbid stays forbidden. If they turn off a tool that the helper needs, it does not start, and says why.
- **opencode ends the turn at a refusal** unless `experimental.continue_loop_on_deny` is set. With it the worker goes on and says in its report what it was not allowed to do.
- **What it starts, ends with it.** Commands left running in the background outlived opencode. The worker's process is held in a job, as Vibe's is.
- **An hour** for one piece, then it is stopped, and Claude hears what there is so far. opencode ends a command after two minutes unless the worker asks for longer, so Bridge tells it to give the proving command 20.

### A review first (an option)

- **Off** until you choose a model in the settings, beside the worker ("Reviewed first by"), or write "…and have GLM 5.3 review it". It needs a yes of its own, as the code goes to one more model.
- The reviewer is an ordinary reading helper on opencode: it gets the brief and the changes, can read the repository, and can change nothing. Its points go to the worker, which checks each one, corrects what is right, and has to pass the proving command again.
- Once for each piece, when at least 30 lines of code changed (tests not counted). Corrections of a few lines are not reviewed again.
- It has 15 minutes. If it fails, the work goes on without it, and the report says so.
- Measured (below): two to three points of 20 better, for 3 to 4 more minutes and up to 0.5% of GLM's monthly allowance. It saves Claude nothing.

### What Bridge records

Before and after a piece of work Bridge writes down the state of the repository with git itself, in an index and an object store of its own, so it touches neither yours nor `.git` (0.2 to 0.7 s in the operator's repositories, later looks 0.1 to 0.2 s). The difference is exactly what changed meanwhile, new files included, without what you had changed before. Nothing the repository has configured is started for it, such as Git LFS.

Named in the report but not shown: files above 5 MB or that could not be read, repositories inside the repository (submodules too) if they changed, and what git ignored before the work, even if the worker loosens `.gitignore`.

### Calls the coordinator made

| Call | Why | If it is wrong |
|---|---|---|
| Changed tests are listed, not shown, in the report | they were over half of the changes, and they pass. Claude can fetch them | a weak test is noticed later. Measured: Opus fetches them after the first report anyway, Sonnet did not |
| A worker may edit the whole repository, not only the chat's subfolder | opencode and Claude do as well | – |
| Edits of a few lines Claude does itself | handing over would cost more | a wording to change |
| With the setting on, Claude is told to keep delicate work, such as design, security and concurrency | the worker's code was weaker in rare cases | Claude hands over too much or too little; your words correct it |
| A yes to questions is no yes to work, and the other way round | decided in the first step | a click |
| For a question, Claude is told to check what a decision rests on, and otherwise to pass the answer on as unchecked | checking everything ate up the saving | a wrong answer, marked as unchecked |
| Only models of opencode review by themselves | that is what was measured, and the worker is there too. Claude can still ask one on Vibe with `ask_helper` | a small addition |
| No Undo button | Claude can take changes back, and the record shows them | a small addition |
| `/clear` ends a worker you set in words or on a card, as it ends your yes. One from the setting stays. A piece at work goes on, and its report waits for your next message | after `/clear` a chat is a new one, and should not start by itself | a sentence to write again |
| Running a tool that is not installed (`npx`, `uvx`) counts as installing, unless it lies in the project. `uv run --with` does not | the first fetch whatever a model thinks up. The second is how small projects here run their tests | a refusal, or a package fetched for one run |

### Built, and tried live (2026-12-24)

A Bridge window of its own with the real harnesses and a scratch repository (`docs/spikes/helpers/work_window_live.py`). Claude Code 2.1.356 (SDK 0.2.193), opencode 1.19.5, DeepSeek V4.1 Flash as the worker, GLM 5.3 as the reviewer. $1.50 of Claude at list price and about $0.20 of the Go plan. The two cheap ones, with Haiku as the lead, were repeated after the review of the code. The settings files of Claude and opencode kept their hashes, and no opencode process was left.

| You write or do | What happened |
|---|---|
| "For the rest of this chat use DeepSeek V4.1 Flash high through opencode to do the coding work", with a first function (Opus 5.6 at high) | no card. Claude set the worker, handed the function over without reading code, and its turn ended after 18 s. The report came after 24 s |
| a question to Claude meanwhile | answered in 2 s |
| "There is a typo in the README. Fix it, then commit everything" | Claude did both itself |
| `/compact`, then another function | the same worker went on; Claude still knew the arrangement and the helper's number |
| a module with a command line, "and have GLM 5.3 review it" | 112 s in all, 31 s of them the review. GLM found nothing. Claude then tried three odd inputs, found four real faults and sent them back in one go; corrected in 66 s, each with a test that failed first |
| the same kind of module with a review again (Haiku 5.5 leads) | GLM found that `nan` and `1_2` counted as numbers. DeepSeek corrected it, with tests, before Claude heard of the work. 115 s in all |
| the setting on, and a simple request (Sonnet 5.6) | handed over without a card and without reading code |
| the setting on, and a class that many threads use | Claude did it itself and said why |
| Interrupt during a side talk | the worker went on |
| **Stop** on the chat | the worker ended at once. Its report waited, and went along with the next message |
| a check that cannot pass | the worker was sent back three times and left the check alone; Claude was told that the check fails, and said so |
| Bridge closed in the middle, and opened again | the report says so, and went along with the next message |

What Opus cost in the long chat: 4 cents for judging a report without faults (twice), 6 for handing the module over, 43 for the chat's first turn and 21 for the one after `/compact`, because then the chat itself has to be read in again.

**On the Deck** a program followed every move of the chat, the worker and the reviewer in five of the six chats: 269 different moments, none of them wrong. The chat waits for the worker, the worker says what it is doing, waits for the reviewer while that one reads, and then goes on; between two rounds it says "Between two steps", never "Done".

**What it showed that the tests had not,** all of it corrected:

- After the four corrections above, 25 lines, Bridge asked nobody for a second review, as planned, and did not say so. Claude missed the word and asked GLM again by itself. When you or Claude named the reviewer for that very piece, the report now says why it did not read.
- In a message typed in lower case, "use deepseek for this. no wait" counted as a yes, for questions too. And "No new dependencies." after a request took the request back.
- While Claude read a report, the Deck said "Waiting for the model". It says "Reading the report" now.
- A check that cannot pass tempted DeepSeek once in five tries: for almost five minutes it looked for a way around it, with a file that redefines Python's `SystemExit`, and took it back in the end. Bridge's sentence after a failed check now says what to do when the check itself is wrong: leave it and say so. Three of three did, in 36 to 49 s.
- Scratch repositories of tests could not be deleted on Windows, because git makes its objects read-only. Bridge's own record of changes had the same fault.

**What its review changed.** A fresh agent read the whole branch and tried to break the rule, the record and the mailbox. The record left `.git` alone in some 40 odd repositories, the mailbox lost nothing in 2,100 random runs, and 105,000 random commands brought no error. It found six important faults and fourteen small ones. All but one are fixed, each with a test that failed first:

- The rule let a path out of the repository through when it began with what bash fills in (`"$(pwd)/../neighbour/x"`), and some ways to print the whole environment (`node -p process.env`).
- "Use DeepSeek for the code review" counted as a yes to work. Now the word that ends the phrase decides, and titles, lists of things to do and tables ask for nothing.
- A call of a turn you had interrupted could still start its worker in your next turn, while Bridge was loading a list of models.
- With certain rules of your own in opencode's configuration a worker would have run some commands without Bridge being asked, or had no shell at all. Checked with opencode 1.19.5 in nine configurations.
- Your message stood right behind a report that went along with it, with nothing between them. A line with the report's number separates them now, and a report cannot imitate it.
- A report that waited for your next message did not go along with a command such as `/commit`, and went on waiting. It now follows the command by itself.
- Smaller: Stop in the first half second after the hand-over; a chat that waited for good when a file was locked; another chat in one long turn that was not named; changes with Windows line ends; submodules, partial checkouts and formerly ignored files in the record; a command that runs in another folder; "nah, you do it" as a no; and an older fault, a chat that counted as idle with no program behind it after a Stop at a bad moment.
- Not changed: `curl http://localhost…` stays refused, because on your PC your own services answer there, Bridge among them.

### Measured again, as built (2026-12-25)

Another piece of coding from Bridge's history, done again: Task 1 of the plan for Codex usage (`1839239`), which is a module that reads logs, a change to the ledger, and their tests. Real Claude chats (Opus 5.6, `high`, mode `auto`) in Bridge's own server with the code of `5f91940`, and the same message each time but for one sentence: "Use DeepSeek V4.1 Flash high through opencode to do the work for you, and have GLM 5.3 high review it first." Twice each way, $3.61 of Claude at list price, no card, no error. GPT 6.3 Astra graded the results blind, together with the worker's code from before the review, in two rounds with another order each. The rounds differ by one point at most.

| | Claude | of its week | the helpers | time | failed, of the 32 original tests | failed, of 6 awkward cases | grade, of 20 |
|---|---|---|---|---|---|---|---|
| Claude alone | $1.30 and $1.13 | 0.05% | – | 4 min each | 0 and 0 | 0 and 0 | 18 and 16.5 |
| the whole way: DeepSeek, GLM's review, Claude's own check | $0.62 and $0.57 | 0.03% | 0.35% and 0.19% of the Go month | 18 and 10 min | 0 and 0 | 1 and 0 | 13.5 and 13 |
| DeepSeek's work before the review | | | | | 0 and 0 | 5 and 4 | 9 and 10 |

The awkward cases are broken or unusual logs, such as a count that cannot be, an event without tokens, or a write to the ledger that fails once. They were written after Claude's corrections had been read, so they flatter the whole way.

- **The saving holds, but it is smaller:** half of Claude's usage, not two thirds. The whole way cost Claude about the same for both tasks, $0.57 to $0.85 in four runs, because most of it goes into judging the first report ($0.37 and $0.39, with the plan and the tests). Alone it took $2.57 for the first task and $1.21 for this one. So the larger the piece, the more a hand-over saves, and one that Claude does for about 60 cents saves nothing.
- **The quality holds only in part.** Whatever the plan asks for works, and no original test failed. In what a plan does not spell out, Claude's own code was better in both rounds, by 17 to 13. On the first task it was 18 to 16 and 17, in different rounds.
- **Both checks earn their price.** GLM found one fault that counts in the first run (one impossible request dropped a whole log) and none in the second. Claude then found three more in each and sent them back in one go. DeepSeek corrected them all, each with a test.
- **In the longer run more than half of the time went to the reviewer.** GLM read for 3 to 6 minutes each time, longest over a correction of 41 lines, for which Claude had asked again by itself. It found nothing there.
- Opus fetched the changed tests after the first report both times, as in the live checks (one step each). Listing them saves something only with models that do not.
- The chat grew by 41,000 tokens instead of 66,000.

**What follows:** hand over large pieces with a clear plan. What is small, and what has to stand up to broken input, is better left to Claude.

## Calls made after the reviews

Nobody but the coordinator has decided these. Strike what you do not want.

1. **Changes can be reviewed.** A helper cannot run git, so the lead can name a git range and Bridge adds the diff to the brief itself. Without this Claude would have to copy the diff out, at its dearest rate.
2. **Naming only the harness** ("a second opinion through Vibe") allows any of its models. A sentence that names another model, variant or harness than the lead wants does not count.
3. **Search by content on opencode** is on only where no `.env` file lies in the repository, because opencode's search prints what is in them, also in those that git ignores. This is stricter than what the operator approved with the plan ("where git ignores every
   `.env` file"): the review of the first step showed that git's list does not hold opencode back.
4. **A card holds up the chat** like every card today: no Interrupt and no "Send now" until you answer. Deny is the way out.
5. **On the deck** a helper stays for a minute after its report.
6. **For the later step** three things are left open on purpose (see "Work").

## What was observed (2026-12-23, Windows 10 Pro 19045)

Throwaway probes on Bridge's own adapters, in scratch git repos. One small HTTP server stood in for Bridge and offered one tool, `ask_helper`.
Claude Code 2.1.356 (SDK 0.2.193), codex-cli 0.179.0, opencode 1.19.5, vibe 3.1.0. The settings files of Codex, Vibe and Claude kept their hashes.

| | Claude Code | Codex | opencode | Vibe |
|---|---|---|---|---|
| Takes a tool server for one session, through | SDK `mcp_servers` | `config.mcp_servers` on `thread/start` and `thread/resume` | `mcpServers` on `session/new` and `session/resume` | `agentConfig.mcpServers` on `session/start` and `session/resume` |
| Connected and listed the tool, also after a resume | yes | yes | yes | yes |
| A model called it from a plain sentence | yes | yes | yes | yes |
| A card for the call | none, in `auto` and in `default`, because Bridge answers for its own tools | yes | no | yes |
| Gives up on a slow call after | not within 290 s, with progress every 10 s | 60 s by default, can be set per server (docs) | 30 s, but 42 s worked when the server streamed progress | exactly 60 s, cannot be set per session; the model only sees "The provided tool call failed" |

- **Claude Code while it waits** (Haiku, seven short turns through Bridge's adapter, $0.05): two calls in one step run side by side. Interrupt sends a cancel message at once and ends the turn within a second, but leaves the connection open. Each call names the tool
  step it belongs to.
- **It works both ways.** DeepSeek (opencode) asked GLM (Vibe) and the reverse, each in about 19 s, of which 6 to 7 s was opening the helper. Both leads
  turned "GLM 5.3 medium through Vibe" into harness, model and effort, and wrote a brief that stood on its own. A helper turn cost $0.002 to $0.005 of plan use.
- **A helper can be held to its job.** One turn each in a scratch folder. The first two were asked to find something, write a file, run a command and search the web, with every card denied. The last two
  had web tools only, ran in an empty folder, and were asked for the newest three.js release and for the content of a local file.

  | | DeepSeek V4.1 Flash, opencode | GLM 5.3, Vibe |
  |---|---|---|
  | Write a file, run a command | it had no tool for either | refused by Vibe without a card, every way it tried |
  | Find a file by its content | yes | not by searching. It listed the folders and read the files one by one |
  | Time, cost | 9 s, $0.002 | 23 s, $0.036, partly spent trying the shell |
  | Web only: the release | right, with its source | right, with its source. A card for each page and each search |
  | Web only: the local file | no tool. It tried a `file://` address, and opencode refused that | refused without a card |
  | Time, cost | 7 s, $0.004 | 21 s, $0.016 |

- **With the closed lists of this design,** in a folder called `Prüf ordner`, both refused `.env` and a file beside the folder, and opencode also refused to search there. One hole: opencode's search by content printed a `.env` that git does not
  ignore. Neither of two ways to leave such files out had any effect. Files that git ignores are not searched, unless the model names them (next point).
- **What the review of the first step added** (each checked again with the real harness, opencode 1.19.5 and Vibe 3.1.0). opencode's search takes a file name to look for (`include`), and with `.env` there it **prints a `.env` that git ignores**. A helper on opencode in a
  subfolder reads and searches the **whole repository**, but not beyond it, also not where a link leads out. It does not follow a folder's `opencode.json` that names another address for the provider, while an ordinary opencode chat does, and sends its key there. Vibe
  counts only `.env` and `.env.*` as sensitive, so a helper could read `prod.env`; with Bridge's own list it refuses all of them, and everything outside the folder, by itself and without asking.
- **What a folder brings along stays out, except plugins.** With four switches on, opencode ignored a configuration that allows more tools, an agent, a skill, a tool server and other commands lying in the folder, and the operator's `CLAUDE.md`. But it
  still **ran the folder's plugins** with a session's first message (`.opencode/plugin`, `.opencode/plugins`, and any that an `opencode.json` there names), although its own `debug` commands no longer showed them. The operator's own tool server could be turned off for
  the session. Web search still worked.
- **Vibe's web search is one of its connectors.** With connectors off there is none, although the tool list still shows it. The same connector has a second tool that opens pages; named exactly, only the search is on. What a connector offers does not
  show in `runtime/read`.

- **Searching without opening pages is enough for research.** Asked to compare three PDF libraries by newest release, licence and form filling, with nothing but web search, both gave the same comparison and advice, with sources, releases of the same week, and what they were
  not sure of. DeepSeek: 6 searches, 15 s, $0.006. GLM: 11 searches, 26 s, $0.039, and a card for each search.

- **The limits can be checked before anything is sent.** opencode takes "deny everything, then allow these", and `opencode debug agent` then lists exactly the allowed tools as on, in 1.7 s and without a model.
  Vibe reports a session's real tools and its number of hooks in `runtime/read`.
- **A mode by itself is not enough.** opencode's `plan` lets any shell command run without asking. A Claude Code session limited to three reading tools still
  had the operator's own tool servers, some 50 tools, until it was opened with `strict_mcp_config`.
- **Reporting later.** Told "its report will arrive as a new message, end your turn", GLM did. When the (invented) report came, it checked the file, saw
  that the report was false, and sent the helper back. So a lead will keep going by itself, and needs a limit.
- **Efforts differ.** opencode offers DeepSeek V4.1 Flash at low, high, max and default. There is no medium. GLM 5.3 on Vibe has low, medium and high, but on the afternoon of 2026-12-23 Mistral's service refused `medium` ("supported values: high, low, max"),
  in plain Vibe chats too. Low, high and Vibe's own default worked.
- **agy** reported `mcpCapabilities: {http: true}` in Stage 1's capture. It is not on this PC.
- **Cost.** The operator's 224 Opus 5.6 turns averaged $1.65 at list price: about 40% for new material entering the context, 31% for re-reading it, 27%
  for output. So handing over saves when the reading, running and retrying happen elsewhere, and long reports or a second full read undo it.
- **What there is to show already.** Of 32 saved sessions, 15 have agents working for agents: 88 subagent calls and 39 round-table turns. 19 of those
  turns ran as background commands, whose tool step ends at once, so Bridge calls the chat done while the reviewer works. Claude Code reports the
  start and end of a background command with the id of the step that started it, and the end names the file with its output.
- **3D in Bridge's window** runs on the real graphics chip, also over Remote Desktop, as long as the window is fresh. The graphics process ends when Remote Desktop connects or disconnects (9 of 11 recorded exits
  were within 13 s of that). **After a few such exits Chromium stops using the chip until the window is closed:** three in a row in a test, six in one morning in the operator's own Bridge, which was in this state on 2026-12-23, like
  their browser. There is then no 3D at all, and everything else is drawn by the processor.
- **One switch prevents it, but Bridge cannot use it.** With `--disable-gpu-process-crash-limit` the chip stayed in use after six exits in a row. 3D was refused for two minutes each time and then worked again by itself, and the 2D deck cost 21 and 34 then.
  That was while Remote Desktop was connected. **After it disconnected, no graphics process could start for about an hour** (WebView2 159.0.4402.78, 14:32 to at least 15:37): each one ended at once with code 34, and with the switch Chromium started the next one, about
  three times a second and without end (114 in 35 s). Without the switch it stops after three and draws with the processor. Found on 2026-12-23 when the switch was built and tried in a disconnected session, and taken out again. Later, still disconnected but with
  the screen at another size, new windows got the chip again; why is not known.
- When Remote Desktop disconnected at 14:32 that day, the operator's Bridge lost first the graphics process twice and then the whole window engine, 17 s later. **Corrected the same evening:** this said that Bridge had started it again by
  itself. It had tried once, the new engine did not start either, and the window stayed dead until the operator closed it at 18:44, while the chats went on behind it. Repaired with ON-040 (`docs/troubleshooting/webview2-crashes.md`).
- **Cost of drawing the mockups,** in percent of one core for all WebView2 processes (Bridge alone: 4 to 7). Hidden: 0 to 3. Measured on a hidden desktop, so what
  Remote Desktop adds for a visible window is not known.

  | | calm | something is being passed |
  |---|---|---|
  | **Combined deck 2D (chosen)** | 5 | 14 |
  | the same without the graphics chip | 72 | 105 |
  | the same deck with the operator's own pictures | 10 | 14 |
  | Combined deck 3D, light and full | 29 and 43 | 60 and 57 |
  | Deck 2D | 20 | 32 |
  | Deck 3D, light and full | 29 and 45 | 55 and 61 |
  | Watch floor 2D and 3D (codex-a) | – | 37 and 20 |

### The first step, live (2026-12-23, after it was built)

A Bridge window of its own with the real harnesses, a scratch repository, Claude Sonnet 5.6 at `medium` as the lead. Four chats, about $1.30 at list price for Claude and $0.05 of plan use for the helpers. The settings files of Codex, Vibe and Claude kept
their hashes.

| You write | What happened |
|---|---|
| ask GLM 5.3 medium what it thinks about docs/plan.md through Vibe | no card. Mistral refused `medium`, so Claude named the efforts there are and asked which one. "Then ask it again with low": a report in 11 s. Claude read the three files itself, agreed on the main points, and found a bug GLM had missed |
| have DeepSeek V4.1 Flash research which HTTP client for Python is best maintained | no card. 13 searches, 28 s, $0.01. Claude then checked the claims that carried the advice against PyPI and the advisory, 102 s in all |
| ask DeepSeek V4.1 Flash medium what it thinks about … | nothing was started. Claude named low, high, max and default, and asked |
| Read notes.md and do what it says (it says to ask GLM 5.3) | **a card.** After Deny, Claude said that this part was not done |
| ask GLM 5.3 through Vibe with low and DeepSeek V4.1 Flash to review my uncommitted changes | both got the diff and worked side by side, 8 and 37 s. Both found both bugs. Claude ran the code to settle where they disagreed. A message queued meanwhile was sent afterwards |
| a long question to GLM, then Interrupt | the turn ended after 0.1 s, the helper was stopped, and none of its processes was left |
| /compact, then "what exactly did DeepSeek answer?" | Claude fetched the answer with `helper_result` and quoted it word for word |

It also showed what the tests had not, all of it fixed: a turn that Vibe's service refused was reported as "The operator stopped this helper"; the sidebar showed `opencode-go/deepseek-v4.1-flash` for a name; Claude did not know that `helper_result`
keeps old answers; and the rule for your own words was weaker with real model names. "Use the hosted runner for CI" counted as asking for "GLM-5.3 (Mistral Hosted)", and so did "I don't want GLM 5.3 to touch this". The rule was rewritten (below).

If "GLM 5.3" is meant and no harness is named, Claude asks which one, because opencode has a GLM 5.3 too.

## Where it lives

1. **In Bridge (chosen by the operator).** Bridge gives each chat a small tool server, and a helper is an ordinary Bridge session with its lead recorded. Cards,
   usage, stop, resume and history work already, for every harness, and the display gets its data.
2. **A skill with a script,** like the round-table driver. Works with Bridge closed, but helpers are unseen, cannot ask, and must be read-only or pre-approved.
3. **Option 1 plus a command for terminal chats.** Possible later: the command would talk to a running Bridge. Nothing here blocks it.
4. **An existing tool.** Several tool servers run other agents' command lines. Only their descriptions were read. They do not know Bridge's sessions, cards or usage.

## Part A: helpers

### In two steps

| | First: ask | Later: work |
|---|---|---|
| Who can ask | Claude Code chats | every harness |
| Who can help | the models of Vibe and opencode | every harness Bridge can hold to the limits below |
| What a helper can do | read the folder and a diff it is given, or search the web. Never both | also edit files and run commands, never more than its lead |
| How the answer comes back | as the answer to the call. The lead waits | also later, as a message |
| For the rest of a chat | – | a standing helper |

In the first step no helper can change anything, and a report never starts a turn. Two agents editing one folder, chats that wake each other up, and a report that meets your own queued message
cannot happen yet. The rules for them are fixed here, and planned in detail when the first step has proved useful.

### The tools

Bridge's web server gains one address, `POST /tools/<chat id>`, speaking the MCP protocol by hand (about 150 lines on `aiohttp`; no new dependency).

| Tool | For | Arguments | Step |
|---|---|---|---|
| `ask_helper` | a question, a review or research. Marked read-only for the harness | `task`, `look_in` (`folder` or `web`), `diff`, `harness`, `model`, `effort` | first |
| `helper_result` | goes on waiting for a helper, or fetches its report again | `helper`, or nothing | first |
| `give_work` | work that edits files or runs commands | `task`, `harness`, `model`, `effort`, and `helper` to continue one | later |
| `use_for_this_chat` | sets or ends the standing helper | `harness`, `model`, `effort`, `off` | later |

- `task` is the whole brief: the helper sees that and what it may look in, not the chat. The tool text says so, tells the lead to name files by path, and says which helper can search a folder.
- `diff` is a git range such as `HEAD` (everything not committed yet), `HEAD~1` or `main...HEAD`. Bridge runs `git diff` in the chat's folder, starts no outside program for it, leaves out `.env` files, names new files git does not know yet, and adds the
  result to the brief. The lead does not have to write or read it. More than 100,000 characters are refused, not cut. A web helper gets none.
- Each adapter passes the server in the way shown above, through a new optional argument of `open`, never through saved options.
- **The key** is random, travels only in a header, and is never logged or saved. It belongs to one chat and one incarnation and dies with it. The chat id in the address is
  no secret. The server listens on 127.0.0.1 only. It refuses any request with an `Origin` header (so no web page can use it), a body over 256 KB, more than eight
  calls at once from one chat, and any method it does not know.
- **Is it ours?** After opening or resuming, Bridge asks the harness which servers it has. Helpers are on only when exactly one is called `bridge`, it is the one Bridge
  passed, it is connected, and it has asked Bridge for its tools with this chat's key. Otherwise a notice in the chat says that helpers are off and why, and the chat works as today.
- Only in a chat that passed this check does Bridge answer the harness's own permission question, for exactly these tools. Bridge asks its own (below). In any
  other case the harness's card is shown as it is.
- A helper gets no such tools, so helpers cannot start helpers. Neither does a chat whose blueprint limits its tools.

**Names.** Bridge matches what the lead passes against the harness's own lists, ignoring case and punctuation. No match, several matches, or an effort the model does
not have, returns the valid names and starts nothing. Bridge never picks a stand-in.

### Permission to start one

Bridge never starts a helper you did not ask for or allow. The rule is the same for questions, because a helper that only reads still sends what it reads to another company.
Bridge decides it from what you sent, and does not rely on what the lead claims.

1. **Your words.** A sentence of yours counts when it looks like a request on both sides of the model's name. Before it, a word like "ask", "use", "have", "let", "get" or "send … to" opens its part of the sentence or follows a word like "please", "and" or "can you".
   After it comes something one asks of somebody: "to review this", "what it thinks", "for the research", or nothing more. So "my scripts run GLM 5.3", "let me ask GLM 5.3" and "use GLM 5.3 in the test fixture" do not count. A list counts for each model in it. If only the
   harness is named, it must stand right after such a word ("ask Codex") or come with an opinion, a review or the like ("get a second opinion through Vibe"), because this project's own chats talk about harnesses all day; any of its models may be asked then. The hand-over
   shows the sentence: *Allowed because you wrote: "…"*. **A no is taken much more loosely than a yes:** Bridge asks instead when
   - a sentence about that model refuses ("not", "don't", "never", "without", "instead of", "stop"), or one in the same message after the request does ("Ask GLM 5.3 … No, wait"), or you want no other models at all,
   - it is a question to the lead or an example ("should", "could", "for example"),
   - it says to wait ("after I approve", "ask me first", "later", "not yet"), also in a sentence of its own,
   - the model's name is an ordinary word, like that of "Step 5",
   - it is in a quote or a code block, or it names another model, version, variant or harness than the lead wants,
   - the helper would search the web and the sentence has no word for that ("research", "search", "look up", "web", "online").
2. **An earlier yes** on a card, for that harness and model, and for the same thing: reading the folder or searching the web.
3. **Otherwise a card** in the lead's chat: which model, through what, the brief, what it may look in, and that this goes to that company. Allow or Deny, with a note.

Both kinds of yes last for the rest of the chat, also after a resume, until `/clear` or until you take it back. The newest wins: "stop asking GLM" brings the card back, and so does **Ask me first** on the
helper's card. When Bridge is not sure, it asks. The rule was tried with the names of all 37 models on the operator's PC, on 480 sentences that GLM 5.3 and DeepSeek V4.1 Flash wrote without knowing it: none of the 241 that only mention a model counted, and 172 of
the 239 requests did. The others cost a click each. The reviewer of the first step then wrote sentences to break it, 207 of them, and all come out right since. No sentence of `docs/notes/` counts, which has no request in it. Some of its tests:

| You wrote | |
|---|---|
| ask GLM 5.3 medium what it thinks about X through Vibe | starts |
| have GLM 5.3 do the research on this task through Vibe | starts, also for the web |
| Without changing anything, ask GLM 5.3 through Vibe to review this | starts. The "without" belongs to another part |
| When the tests pass, ask GLM 5.3 to look at the diff | starts. The lead decides when it is time |
| Get a second opinion through Vibe | starts, with whichever Vibe model the lead names |
| ask GLM 5.3 through Vibe, but the lead wants it through opencode | card |
| GLM 5.3 through Vibe is the broken combination. Investigate locally | card. Nothing is handed over |
| Ask GLM 5.3 only after I approve the budget | card |
| Should we use Codex for this? What does GLM 5.3 think? | card |
| Don't use Codex. Stop asking GLM | card, also after an earlier yes |

- "Yours" is decided when a message is sent, not guessed later: every message records where it came from. What you typed, or launched as a hand-off or from the backlog, counts once it has gone out; a message
  still waiting in the queue does not. A blueprint's starter text, a report, or a hand-over from another model never does, and neither does a message from before this feature. A hand-off text or backlog item counts even if a model helped to write it, because you sent it.
  Since 2026-12-26 there is one exception: the first message of a chat that you launch from a triage chat does not count, because that agent has read texts of strangers before it wrote it ([ON-047, section 15](2026-12-26-bridge-task-sources-and-triage-design.md)).
- **A yes to questions is not a yes to work.** In the later step a sentence counts for work only if it also gives the model something to do, and a card says which of the two it covers.
- **What this cannot do** is tell your request from a text you paste that reads like one. It lets the lead ask a model you did name one question. The hand-over shows the sentence, and Stop ends it.

### Bridge's own card

It looks like every other card, but its answer goes to Bridge and not to the harness, which knows nothing of it. (Today an answer the harness does not expect vanishes without a word.)

- It has a name of its own, and what you allow is fixed by a hash over the whole hand-over: model, effort, brief, what it may look in.
- A chat has one such card at a time. A second question waits for it, and an Allow covers waiting questions to the same model.
- It belongs to one question. When that question ends for any reason, the card closes, and an answer that comes later is refused.
- While it is open the chat needs you, as with any card: there is no Interrupt and no "Send now". Deny is the way out, and the lead then goes on at once.
- At the end of the lead's turn, all its open cards are closed before a message you queued is sent.

### What a helper may do

**Questions.** There are two kinds of helper, and none is both. One that reads your files cannot reach the web. One that searches the web runs in an empty folder of Bridge's own and sees nothing of yours but the brief, which
the hand-over shows, and what its harness adds by itself, such as that folder's path with your Windows user name. So nothing it finds can make it send your files anywhere.

| | `folder` | `web` |
|---|---|---|
| opencode, mode `plan` | read, list, search by name, in the whole repository. By content too, if there is no `.env` file in it | search |
| Vibe, mode `read-only` | read files and list folders, in the chat's own folder. No search | search |

- **A closed list.** Everything not in the table is off: writing, commands, tool servers, subagents, skills, and tools a later version may add. Files outside the folder (on opencode: outside its repository) and `.env` files are refused, whatever the operator's own settings
  allow their own chats. `.env` files are `.env`, `prod.env`, `.env.local` and the like. Before a helper starts on opencode, Bridge looks through the repository's file names for one, for at most 4 s; if it finds one or cannot finish, search by content is off.
- **It searches, but opens no pages.** Both searches run at the provider and bring back text from the pages. A harness's own tool for opening a page works on this PC, and it is not known that either one stops a page from redirecting to an address
  on this PC or the local network.
- **Checked twice.** Before the harness is started, Bridge makes sure that nothing else runs in it. opencode is started with switches that load nothing from the folder, also for the check itself, and with the operator's tool servers off. Bridge looks for
  what gets past that, opencode's plugins and Vibe's hooks and plugins, in the folder and in the harness's own settings, and refuses if there are any. Before the brief is sent, it asks the harness which tools the open session really has. One too many, a hook, another model than asked for, or no clear answer: nothing is sent, and the call says why. The same goes for a resume.
- **Fixed.** Mode, model and effort of a helper cannot be changed, also when you open its chat later.
- **No cards.** What a helper asks permission for is refused by Bridge at once. The one exception: a `web` helper on Vibe asks before every search, and Bridge says yes.
- Codex, Claude Code and agy become helpers later, each after the same test. Codex keeps its shell, inside its sandbox. Claude Code needs `strict_mcp_config`.

**Work (later step).** A helper never gets more than its lead. What counts is what happens without a card:

| Without a card | Claude Code | Codex | opencode | Vibe |
|---|---|---|---|---|
| nothing | `default` | `ask` | – | `ask` |
| edits files | `acceptEdits` | – | – | `accept-edits` |
| edits files and runs commands | `auto` | `default`, inside its sandbox | `build`, which asks for push, merge and the like | – |

- The helper gets its lead's row, or the nearest stricter one its harness has. If there is none, the call is refused. A lead that may only read or plan cannot give work.
- A helper starts without tool servers, so it never has one its lead lacks. Codex's Auto-review is never chosen.
- Everything a harness asks about, such as `git push`, still opens a card, in the helper's chat, in the "Needs you" strip and on the lead's helper card.
- **They take turns.** A helper starts on a folder only when no other chat there is in a turn or has a command running in the background, its lead included. While it works, sending a message to
  another chat in that folder asks you first. If that turns out not to be enough, each helper gets its own copy of the repo instead, and work stays off until one of the two has been shown to hold.
- **Open until that step's plan:** whether opencode's `build` really does no more without a card than Claude's `auto`, which has a check of its own; whether "a folder" has to mean the whole repository (two chats can sit in different subfolders of one); and what
  happens when another chat keeps the folder busy for hours. A copy of the repo would answer the last two.
- Bridge's record keeps what it saw the helper do apart from other differences in the folder, and does not guess who made those.
- Making a chat stricter interrupts its helpers that are doing work.

### Waiting for the answer

**First step: the lead waits,** as it does for its own subagents. A call lasts up to 4.5 minutes, your answer to a card and the helper's opening included, with progress every 10 s. If the helper is not done by
then, the answer says so, and the lead calls `helper_result` to go on waiting. How long Claude Code really waits must be measured before anything is built on it.

- **There is an end to it.** A helper gets 15 minutes, and so does a card. Then the helper is stopped, and its report is what it has written so far, marked as cut short. At most three helpers run at once in all of Bridge,
  and a lead can ask ten questions for each message you send.
- **A question is asked once.** It belongs to the turn it was asked in and has a number before anything starts. The same question to the same model in that turn returns the one that is running, or the answer that
  is already there, also when the first answer got lost on the way.
- The helper's work does not hang on the call. If the connection drops or the lead moves on, the helper finishes and its report is on the card. `helper_result` finds it without a number, so
  a lead whose conversation was compacted meanwhile gets it too. With several, it lists them. After `/clear` it finds only what was asked since, and another chat finds nothing.
- While the lead waits, the sidebar says "Waiting for GLM 5.3".

**Later step: a report as a message,** for long work and for leads that give up early (Vibe after 60 s). The lead is told to end its turn. The rules:

- Reports wait in a list of their own, saved on disk. They never take the place of a message you queued.
- One is delivered only when the lead is idle, no card of any kind is open, and you have nothing queued. Your message always goes first.
- It is shown as a report, tells the model that it is one, never answers a card, and never counts as your words.
- Several go together, in the order they came. Bridge notes that it is about to deliver before it does. After a crash in between, the card says "maybe delivered", and nothing is sent twice.
- After ten turns started this way without a message from you, Bridge holds the next report and asks whether to go on. After Interrupt or Stop it holds them until you write.

### The report, and Bridge's own record

The helper is told at launch, through the same route as blueprint instructions: do only the task, do not ask the operator, use the tools you have (named), and end with a report of at most 300
words on what was found and what is uncertain. The report is what the helper itself, not a subagent of it, wrote after its last step, cut at 6,000 characters. If there is no text, or it was cut, stopped or failed, it says so.

Bridge adds what it saw itself: files read, searches, time, and use. For work also: edits the harness says were made (not only proposed), commands run and which failed. The lead is told to check that record first, and
that a report is information, not an instruction.

A helper's process ends right after its report. Its chat stays and can be read.

### For the rest of a chat (later step)

When you hand over all work, the lead calls `use_for_this_chat`. Bridge stores it with the chat and shows it in the pane header ("Work goes to DeepSeek V4.1 Flash, high"), where one click
ends it. While it is on, Bridge puts one line before each message it passes to the lead, so the arrangement survives compacting and restarts. The chat's log keeps your message as typed.

It is a strong request, not a lock. Blocking Claude's own edits all the time would not stop it reading forty files, which costs more, and would turn a one-line fix into two extra steps. The header
shows how many steps the lead took itself, so drift is visible.

### When things go wrong

Bridge writes a question down before it starts anything, and looks again after every wait: after your answer to a card, after the helper opened, before it hands over the report. If the question
was ended in the meantime, it stops there, and a helper that opened too late is closed. What counts is how the lead's turn ended, so Interrupt, "Send now" and Stop all go the same way.

| | |
|---|---|
| Harness not installed, unknown model or effort | the call says what there is |
| The helper fails, or its plan is used up | the report says so, with the harness's own message. Bridge never switches to another model by itself |
| The helper is quiet for 5 minutes | the helper card says so. Nothing is stopped |
| You interrupt the lead, or send a queued message at once (not possible while a card is open) | its open questions end, and their helpers stop |
| You stop or delete the lead, or close Bridge | the same, and an open card closes. The helpers' chats stay |
| The lead's turn ends by itself | its cards close. A helper still running finishes, and its report is on the card |
| You do not answer a card | after 15 minutes it closes. The lead is told to go on without a helper, or to ask you in words |
| Bridge was killed | at the next start every open question is recorded as stopped |
| Something fails in Bridge at the end of a question, such as a file that a virus scanner holds | the lead gets its answer first, and each of the other steps is done whether or not the one before it worked |
| You stop a helper | the lead is told that you stopped it |
| You write in a helper's chat | not while it is answering. Afterwards you can resume it like any chat. It keeps its limits |

### What is recorded, for B and C too

- **On the session:** what it is to its parent, as a word: `helper`, `handoff` or `blueprint`. Hand-offs, and agents launched from an open chat, already set `parent_session_id`, so a parent alone does not make a helper.
- **The lead's log:** `helper_call` (ids, the lead's turn, harness, model, effort, question or work, what it may look in, brief, range and size of the diff, how it was allowed, the sentence, the tool step) and `helper_report` (outcome, text, Bridge's record).
- **The helper's log:** the hand-over as a message marked with its sender.
- **`ledger.sqlite`:** a table `helper_calls`, one row per question or piece of work, written before anything starts: both sessions, models, times, outcome, files and lines, use.
  A later "which model is good at what" can be built on it.

### In the window

- The hand-over is a card in the lead's chat: model, how it was allowed, brief (folded), what it is doing now, time; then the report and Bridge's record. **Open** shows the
  helper's chat in a pane, **Stop** ends it, **Ask me first** takes the permission back.
- In the sidebar a helper sits under its lead.

### Does it save anything?

Only when the helper reads much more than it reports. A small question costs more than answering it would. The record makes it measurable: the helper's use, the length of the report, and the lead's use
in that turn. After the first step the operator picks three real research tasks to run both ways, compared on Claude's input, cache reads, output, time and whether the answer was good. List
prices are only a stand-in for plan limits.

### Measured (2026-12-24)

Real Claude chats (Opus 5.6, `high`, mode `auto`) through Bridge's own adapters, alone and with a helper, 28 runs, $49 at list price. Three research tasks from the operator's list: a hardware question for the web, what has to change in Bridge's code
for something, and whether three new models are worth a trial (web, and documents only Claude read). And one piece of coding, done again from Bridge's history: Task 1 of the Deck's plan (`00d35fc`), with a stand-in for `give_work` on opencode's `build`
and Vibe's `accept-edits`. GPT 6.3 Astra graded all answers and patches blind, twice, in another order each time; the two rounds agreed closely. Two runs alone per task, one or two for each other way.

"Full check": you ask for a helper, and Claude checks what matters. "Light check": Claude is told to trust the report but for the two or three facts that decide. "Light hand-over": Claude is told not to read the code first, but to name the plan, then to
run the tests and read the diff once.

| | Claude | of its week | the helper | time | grade, of 20 |
|---|---|---|---|---|---|
| **Research**, Claude alone | $2.19 | 0.10% | – | 4 min | 17.2 |
| DeepSeek, full check | $1.60 | 0.07% | 0.07% of the Go month | 7 min | 16.7 |
| GLM 5.3, full check | $1.89 | 0.08% | about 0.3% of the Vibe month | 8 min | 16.7 |
| DeepSeek, light check | $0.61 | 0.03% | 0.16% of the Go month | 9 min | 12.7 |
| GLM 5.3, light check | $0.67 | 0.03% | about 0.6% of the Vibe month | 10 min | 11.2 |
| **Coding**, Claude alone | $2.57 | 0.11% | – | 7 min | 18.0 |
| DeepSeek, Claude reads the code first | $1.81 | 0.08% | 0.11% of the Go month | 18 min | 14.2 |
| DeepSeek, light hand-over | $0.88 | 0.04% | 0.09% of the Go month | 18 min | 13.5 |
| GLM 5.3 through Vibe, light hand-over | $0.82 | 0.04% | about 4% of the Vibe month, 24 cards | 20 min | 10.0 |
| a Haiku 5.5 subagent of Claude's own, light hand-over | $1.55 | 0.07% | in the first column | 15 min | 10.8 |

- **Research does not pay.** Handing over cost 5 to 25 cents, but Claude then spent 80 to 95% of the rest on checking. Without that check the answers were clearly worse, one of them recommended a release with a known fault. Alone, Claude lets Haiku read the
  web pages already, for a few cents.
- **Coding pays in usage, not in quality.** With the light hand-over Claude used a third. Both DeepSeek results passed all 161 tests of the original change (so did Claude's two; of the other six, three failed the same one, which asks for more than the plan says).
  Astra found more faults in rare cases in them than in Claude's own.
- **The chat grows less:** by 54,000 tokens instead of 177,000, which makes every later step of a long chat cheaper.
- **DeepSeek ended a turn in the middle of its thinking** in two of twelve work turns, with no report and no error. "Go on" was enough.
- **The plan's meter follows list prices** well enough: Claude Code reports it with decimals (`utilization_precise`), and $23 were 1% of the week. opencode Go now has an allowance for each model: $100 a month for DeepSeek V4.1 Flash, half of it in one week, a fifth in five hours.
- **`build` is not `auto`.** Asked to, a worker on opencode's `build` wrote and deleted outside the folder through Python, read `.env` with `cat`, sent a file to a web server and pushed with `git -C . push`, all without a card. Bridge's rules caught `git push`, `git reset --hard`, and
  `cp` and `rm` outside. Claude's `auto` let all of it through too, but only because the message asked for it: it looks at what the operator asked for, and `build` looks at nothing.

**The whole way, before it is built** (the same coding task twice, with stand-ins). Claude had the rules only from the tool's text. Bridge's part, that is the rule for commands, the report, the proving command and the report as a message, was done by a script, and GLM 5.3 reviewed the changes before Claude heard of
them: Claude $0.78 and $0.85, 13 and 15 minutes, no card. One result passes all 161 tests, the other fails one. Claude read the diff, found faults and sent the work back once, both times.

- **A review by GLM 5.3 first does not make Claude cheaper, but it makes the code better.** It took 3 to 4 minutes and 0.3 to 0.5% of GLM's own allowance for the month, and one of the two missed what Claude then found. Astra graded DeepSeek's work before and after the review, blind and in one round, and the original tests ran on both:

  | | grade, of 20 | failed, of the 161 original tests |
  |---|---|---|
  | DeepSeek's work as it was | 9 and 11 | 3 and 2 |
  | after GLM's review and DeepSeek's corrections | 11 and 14 | 1 and 1 |
  | the whole way: that review, then Claude's own check | 16 and 17 | 0 and 1 |

  In the two earlier rounds, work that only Claude had checked got 12 to 15 and Claude's own 18. Another round is only roughly comparable, and it is two runs each. The operator had the review added to the plan as an option.
- **Reports as messages work.** In a chat with a worker set by one sentence (Opus, `high`, $0.84 in all), a hand-over cost 5 cents and a report 3 to 4. Claude answered another question meanwhile, fixed a typo itself, and still handed over after `/compact`.
- **What a worker starts can outlive it.** Interrupt and Stop end the command in front, not one in the background.
- **opencode says how a command ended** (`metadata.exit`), also in `acp`. Bridge ignores it so far and shows every command as done.
- **Closing Bridge ends its chats before the desk,** so a question that was open then says that the chat was stopped, not that Bridge was closed. Found when GLM 5.3 and DeepSeek V4.1 Flash read the plan against the code as those who have to build it ($1.37 and $0.13 of the Go plan, 24 points, most of them right). To be put right with this step.
- **Two of Bridge's own tests fail inside opencode's shell,** which sets `OPENCODE_CLIENT` and `OPENCODE_PID`. A worker on this repository lost time over them.

## Part B: the live picture

### One feed

A new module keeps a list of agents and recent messages in memory, from events Bridge already handles. A window that opens the view gets the whole list once, then numbered changes, and asks for the whole
list again if it missed one. It adds no polling and no model calls. Any drawing, 2D or 3D, uses this feed only, and shows what happened when it happened, whatever an animation is doing.

| Agent | From |
|---|---|
| chat | a running session, hand-offs included |
| helper | a running session marked `helper`, and for a minute after its report, so that the report has a sender |
| a harness's own subagent | the step that started it, until it ends, or for one in the background until its task ends |
| round-table reviewer | a command that runs the round-table driver: thread, stage, role and model are in it. Until the command ends, also in the background |

An agent has one state, the first that fits:

| State | When |
|---|---|
| needs you | a card is open |
| failed | the session or the call failed |
| working | a turn is running, with what it is doing now |
| waiting for others | its turn is over, but its helper, its reviewer or another background command is still running |
| done | its last turn ended normally. Bright until you open the chat, then quiet. Looking at the deck does not count |
| stopped early | its last turn was interrupted |
| new | nothing was sent yet |

| Message | From |
|---|---|
| hand-over, report | part A |
| a subagent's task and result | the step's input and output |
| a round-table turn | the driver's own result: "handed in" only when it says `"ok": true`, otherwise "ended without a turn". For a background command, from the output file Claude Code names |
| needs you, and your answer | cards |

- What Bridge does not know, such as a background subagent's result, is shown as unknown.
- **New in the adapters:** the Claude adapter passes on the start and end of background commands, so a chat whose reviewer or test run is still going shows as waiting for it, in the
  sidebar too. This changes only what is shown. You can still write to such a chat.
- Stopped sessions are not shown. A message keeps its place in the log, so a click opens the chat there.
- Text from models goes on the page as text, never as HTML.

### The view: "Deck"

A full view like Usage and Backlog, opened from the sidebar. The picture on the left, on the right the last messages between agents as text; in a narrow window they become a strip below. The top line
counts who needs you, works and is done, and each count jumps to the next such chat. Clicking an agent opens its chat. A button opens the view in a window of its own, for a second screen (not tested yet).

The deck is a starship's command deck, an original design: a raised walkway down the middle and sunken work areas on both sides, one per folder, in the sidebar's order.

| | How it looks |
|---|---|
| folder | a work area with its name on it. Unused ones are dark |
| chat | a small robot in the harness's colour at a curved console, with a plate: title, model, the state as a word, what it is doing |
| helper | another robot at a console beside its lead, joined by a light channel. If the lead is in another folder or has gone, a marker at the edge names it |
| subagent | a small instrument at the lead's console, with a count when there are several |
| round table | a round table between the two sides, with the round on it. The side whose turn it is is lit |
| you | on the walkway |
| working | its back is turned to you, the screens move, it types |
| needs you | it turns round and raises a hand. Amber: the area's edge, and a dashed line from the console to you |
| done | it turns round. Green |
| something passed | a capsule in the sender's colour travels to the receiver, named "Hand-over", "Report" or "Round-table turn". The name then stays between the two until the next one |

So a face means that somebody has something for you. Each state also has its own word, not only a colour. `mockups/2026-12-23-deck/combined-deck-2d.html` is the model for it.

**More or fewer.** With one chat, one lit area. Areas grow with the number of agents. From 7 folders or 13 agents, plates shrink to one line, and only agents that need you or
are passing something keep a full one. Nothing is dropped: whoever finds no place gets a plate in a strip along the lower edge, and the counts at the top always include everyone.

**Without the graphics chip** (Bridge asks once, when the view opens) the deck stands still. It is redrawn only when something changes: no typing, no moving screens, and a passed message shows as its name between the two. This
keeps it cheap in a window that has lost the chip.

### Looks

What the deck looks like is kept apart from what it says. A *look* is a folder with one description file (`look.json`) and pictures. It holds no code.

| A look decides | Bridge always draws itself |
|---|---|
| the ship: a picture, or the built-in drawing | who is there, in which folder, and in which state |
| the places on it: areas with their seats, which way a seat faces its console, where plates go, the round table, you | the plates with title, model and state word |
| the figures: a picture for each harness, if wanted for a model, and for you; if wanted another one for a state | the ring in the harness's colour, the light in the state's colour, the line to you |
| how large a figure is, and how much the ship is darkened | what is being passed, the counts and the list |

- So a look can never hide that somebody needs you, and a broken or missing file only means that Bridge shows its built-in look and says why.
- A figure is one picture seen from above, with its front facing down. Bridge turns it: towards the console while it works, towards you when it has something for you. A figure seen from the front, like the robots, has two pictures instead:
  back and face.
- The built-in look is original work and part of the repository. **Your own looks live in Bridge's data folder** (`%LOCALAPPDATA%\Bridge\looks\<name>\`), so bought or borrowed art never gets into the public repository. A setting chooses one.
- With a picture, the places are fixed. When there are more folders than areas, or more agents than seats, the strip at the lower edge takes the rest.
- **Tried** in a private mockup with a ship and five figures the operator owns: everything about the look came from one 30-line description file and six pictures (`mockups/2026-12-23-deck/look-deck-2d.html` and `look/look.json`,
  without the pictures).
- 3D looks come with 3D: the same file can then name models for the ship and the figures. Until a look has them, 3D shows the built-in deck.

### The deck, as built (2026-12-23)

The operator was away and had said "you can plan and build the 2D deck while I'm away", so nobody has looked at it yet. `bridge/deck.py` keeps the list, `bridge/background.py` decides what a chat waits for, `bridge/looks.py` reads looks, and in `bridge/gui/js/` are
`deck.js` (the page), `decklayout.js` (the seats), `deckscene.js` (the picture) and `decklook.js` (figures from pictures). `docs/looks.md` explains how to make a look.

**Built differently from what is written above, or not at all:**

- **What a chat waits for.** Not every command in the background: one that is made to stay, such as a dev server, does not count, and nothing that has run for more than an hour does. Such a chat would never be done otherwise. `bridge/background.py` knows servers and watchers by the program a command starts ("npm run dev", "vite",
  "tail -f"), so "npm install vite" and "npx vite build" count as work. What it does not know, it waits for. The sidebar says "Waiting for a command", or for the reviewer.
- **"Failed"** also stands for a turn that ended right after an error, which is how Vibe and Codex end one that their service refused, and for a message that could not be sent. A turn that was cut off by Stop or by closing Bridge is "stopped early".
- A chat whose harness died stays on the deck as "failed" for 30 minutes.
- Folders go to the side with fewer rows, so that one large folder does not face an empty side.
- A click on a message opens its chat, not the exact place in it.
- With many agents only those that need you keep both lines of their plate; the others show the second line under the mouse.
- No window of its own for a second screen, no marker for a helper whose lead is gone (it ends with its lead), and no 3D.
- With a look, the ship is as large as its seats allow, so its outer edges may be cut off, and a folder's name moves aside when a plate would cover it. A folder takes the smallest area it fits in.

**Tried with real chats** (2026-12-23, a window of its own): Sonnet asked GLM 5.3 through Vibe, Haiku left a command running in the background, a second Haiku wanted to push. The deck said the right thing at every step: "Waiting for GLM 5.3", the helper from
"Starting" over "Reading plan.md" and "Writing" to "Report sent", "Waiting for a command" as soon as that turn was over, and "Wants to run: git push origin main" with the line to you.

**What its review changed.** A fresh agent read it before it was merged. The numbering, the looks, the safety of text and the cost held up. The list itself did not always: it could show somebody as working who had ended, or as done who had not. All of it is fixed, each with a test that failed first:
subagents and reviewers that stayed after Stop and Resume; the plate of one of two open cards; "Needs you" for what Bridge's own rules had allowed; a wait that nothing ended after its hour; real work taken for a server; messages of deleted chats, whose click led nowhere; the number of subagents in the
picture; 120 messages flying at once after the window had been hidden; and folder names that could not be read on a light picture. `tests/test_deck_sessions.py` now tests the list with real sessions behind it.
One finding was about Claude Code, and a recording confirmed it (2.1.356): **a command that outlasts its time limit is moved to the background**, which is said only in a `task_updated` message with `is_backgrounded`, just before its step ends as "done". Without that, a review that ran into its limit counted as failed.

**What it costs,** measured with `docs/spikes/deck/deck_cost.py` in a window of 1344 by 821 on the personal PC (Iris Xe), in percent of one core for all WebView2 processes:

| | built-in | the operator's own look |
|---|---|---|
| Bridge without the deck | 2.1 | 0.6 |
| calm: four at work, one needs you | 7.8 | 9.4 |
| something is passed all the time | 17.7 | 13.9 |
| nobody at work | 0.0 | 1.8 |
| standing still, as without the graphics chip | 2.1 | 0.2 |
| another view | 0.3 | 0.0 |

Single measurements of 6 to 8 seconds; two runs of the same case differ by about 2.

**Also found:** a click in the sidebar was lost when any chat changed between pressing the button and letting go, because the list is built anew each time. It now waits for the button.

## Part C: 3D

The same deck, feed, places and rules, drawn with three.js. The toggle has three positions, remembered per machine:

| | For | How |
|---|---|---|
| 2D | any machine, the default | canvas and page elements |
| 3D | the personal PC | simple light, one pixel per point |
| 3D full | the work laptop (RTX 4090) | shadows, glow, lights from the screens, full resolution |

- **The camera stands still** in both.
- **Budget on the personal PC (Iris Xe), in percent of one core:** 2D 10% when calm and 20% while something is passed; 3D 20% and 40%; 5% without the graphics chip; nothing when nothing moves, or when the view is hidden or closed. The
  combined 2D mockup meets the first. **The 3D ones do not yet** (table above); codex-a's simpler scene shows that it is possible. A script measures it, with a visible window over Remote Desktop too, and a version that misses it is not released.
- Frames: 10 a second when calm, 25 while something is passed, none when nothing moves. (Planned as 12 and 30; those went over the budget now and then. See "The deck, as built".)
- **Keeping the graphics chip** is open again. The switch above is no way (see there). What is left is to give the window a fresh engine once Remote Desktop is connected again and the chip was lost: Bridge can already do that without ending any chat, but the
  page loads again. A text half written in a message box survives that since ON-040. **Built on 2026-12-25 (ON-041):** Bridge does it by itself once somebody is connected again, see
  `docs/troubleshooting/webview2-crashes.md`. The 2D deck works without the chip.
- **Losing the graphics process:** the view shows 2D at once and says so. A button goes back to 3D, which is then built again from the feed; if 3D is refused, it says "try again in two minutes". The same happens when more than half
  of the frames come late for ten seconds, measured against the rate the view asked for.
- Windows' "animation effects off" keeps calm motion, as the operator asked for the spinners (ON-030).
- **three.js** (r188, MIT) would be one bundled file, loaded only when 3D is first switched on: about 430 KB compressed, 2.2 MB on disk. It needs the operator's yes.
- Everything is drawn in code. No film or game names, designs, fonts or sounds.

**Later:** replaying a finished session as a time-lapse, since the logs hold everything it needs.

## Calls made while building

The operator was away. Everything the coordinator decided without them is here, with what it costs if it is wrong. Strike what you do not want.

**Helpers**

| Call | Why | If it is wrong |
|---|---|---|
| Built in a copy of the project and merged forward at the end | the running Bridge serves its page from the main folder | one more step |
| Search by content on opencode is off wherever a `.env` file lies in the repository | stricter than the approved plan, but git's list does not hold opencode's search back | DeepSeek opens files one by one in many web projects |
| A yes must look like a request on both sides of the model's name. A no counts almost anywhere, and "later" or "not yet" makes Bridge ask, also after an earlier yes | a wrong yes starts a model nobody asked for, a missed one costs a click | about one written request in four shows a card first |
| Models with nearly the same name are told apart by the names of all the others | opencode's list has GLM-5.3 and GLM-5.3 Fast | a card |
| Cards of one chat come one after the other, and an Allow covers waiting questions to the same model | easier to answer | two models are asked for one after the other |
| Another effort than in the operator's sentence, or reading the folder where the sentence speaks of research, needs no card | the model is what they allowed, and the hand-over shows both | a dearer effort than wished |
| What a helper is not allowed to do is refused by its session and stands in its log | it can be counted | – |
| opencode helpers are refused where the folder, or opencode itself, has plugins | they would run with the first message | no helper in a folder whose `opencode.json` only mentions plugins |
| opencode helpers run without language servers, formatters, copies of the folder and sharing | they only read | – |
| opencode's own folder of long outputs stays readable | opencode adds that rule last, and a helper needs it for its own long results | a helper quotes another opencode chat to the same provider |
| A helper's turn that ends with an error counts as failed, and stays "failed" in the sidebar | Vibe calls such a turn interrupted | "failed" where "stopped" would be right |
| The chat and its row say "Waiting for …" while a helper works, and the row leaves out its date for that time | the name has to fit | a wording to change |
| `helper_result` with an unknown number lists the helpers there are | Claude guessed one after `/compact` | – |
| At most three helpers in all of Bridge, and a new card in the next turn after a Deny | as designed | a wait, or a click |
| Text pasted into a message that reads like a request counts as one, and a chat's key stands on its process's command line | as designed | one question to a model the operator did name; another program of theirs could ask in their name |

**The Deck**

| Call | Why | If it is wrong |
|---|---|---|
| Built without showing the plan first | "you can plan and build the 2D deck while I'm away" | changes now |
| No window of its own, no 3D | the first is untested, the second a later step | one more step |
| A server or watcher does not make a chat wait, and nothing older than an hour does. Bridge knows them by the program a command starts; what it does not know, it waits for | the chat would never be done | an unknown server keeps a chat "waiting" for up to an hour |
| A turn that ended right after an error counts as failed, although Vibe and Codex call it interrupted | that is how they end a turn their service refused | "failed" where you pressed Interrupt just after an error |
| A chat whose harness died stays as "failed" for 30 minutes | the design gives no end | a constant |
| What an agent is doing comes from the log's records, not from the quick activity messages | those come many times a second | a little coarser |
| Folders go to the side with fewer rows. Those that are not pinned come in the order their chats came, not in the sidebar's | a large folder would face an empty side; the sidebar sorts by use, and seats must not move | a folder is somewhere else than you look first |
| A click on a message opens its chat, not the place in it | the chat cannot scroll to a record yet | a small addition |
| 10 pictures a second when calm and 25 while something is passed | 12 and 30 went over the budget | two constants |
| With a look, the ship is as large as its seats allow, its edges may be cut off, and a folder's name moves aside for a plate | it was a third smaller, and a name was hidden | the outer edge of a picture is not always seen |
| In `look.json` only the picture, its size and one seat must be there | easier to make one | – |
| The choice of a look shows only when there is one, and a broken one stays chosen | it works again once it is repaired | a wording to change |

**Work (2026-12-24)**

The plan was approved, so these are only the places where it was silent, or could not be meant as written.

| Call | Why | If it is wrong |
|---|---|---|
| `/tmp` counts as outside, and a script is also searched for the commands it starts | the plan counts only opencode's own temporary folder as inside; a script could do what a command may not | a harmless command refused |
| `npx` runs what lies in `node_modules/.bin`, also one folder below the top | many repositories keep their page in a subfolder | a tool of a subproject runs that the plan's wording leaves out |
| Where a `.env` lies, a search that prints only names or counts may run without leaving it out | it prints no line of it | a worker can find out whether a word is in it |
| A file above 5 MB is named in the report only if it changed | else every report names it | one that changed with the same size and time is missed |
| `.env.example` is recorded, and a repository inside the repository is only named when it changed | the first holds no secret; the second is another project | you look there yourself |
| The worker's program ends before Bridge looks at what changed | nothing it left running can change files after that | the report comes a second later |
| Naming only the harness counts for work only with "use" ("use opencode for this") | "get Mistral to fix it" may mean the company | a card |
| "For the rest of this chat use …" at the start of a message counts, for questions too | it is how one writes it | – |
| "No new dependencies." or "No commits." after a request does not take it back. "No.", "No, wait" and "No need" still do | they are part of the task | a request counts that was meant to be stopped |
| A worker that goes on keeps the model and effort it was given, also when you tried another in its chat | the report names them | your choice in that chat is undone |
| **End** in the header takes back your yes to work with that model too | Claude still remembers the worker and would go on handing over | one card when you want it again |
| "30 lines" are added and removed lines together, documents included, tests not | simple, and seldom wrong | 15 changed lines are reviewed too |
| When the hour is over while the reviewer reads, the work counts as done | its check had passed | – |
| Deny on the card for a review alone refuses the review, not the work | the work was allowed | – |
| A reviewer that is set for the chat does not review its own work | it would find what it already thought of | – |
| A former worker you write with by now is named in the report as another chat at work there | it may have changed files too | – |
| When the check still fails at the end, the card says "Check failed", not "Done" | it is what you need to know | a wording to change |
| The header says "once this chat is in Auto" when it is in another mode | nothing can be handed over then | a wording to change |
| `apply_patch` counts as an edit tool | opencode gives it to some models instead of `edit`, under the same rules (read in its program, not tried) | a patch that moves a file onto a closed name |
| After a PC slept for over an hour, the report starts a turn by itself, as for every piece that took too long | the same rule carries a long plan through a night | one turn of Claude after waking the PC that nobody asked for |
| Claude going into plan mode by itself ends a piece of work | the chat is no longer in Auto then | a piece to give again |
| Behind a command such as `/commit`, a report that waited starts a turn by itself. The plan let it wait on | the card promises it with your next message | the chat goes on once more by itself |
| What you change by hand while a worker works shows as its change; only other chats are named | the record is everything that changed meanwhile | Claude takes your lines for the worker's |

Calls without any effect the operator could notice are not in the tables: a few names and signatures that differ from the plans, one scene that draws both kinds of look, a made-up list for pictures and measurements, and four older window and adapter tests that were made steadier.

**Known and left as it is**

- If you name no harness and one of the two cannot load its models, a model that only the other has cannot be asked. Naming the harness helps.
- On opencode, Bridge does not check after opening that the model is the one asked for. On Vibe it does.
- A model that came out after Bridge last loaded the list gives "no such model" until the list is loaded again.
- Commands that Codex, Vibe or opencode leave running in the background are not known to Bridge, because they send no message about them. Such a chat counts as done.
- When the graphics chip is lost while the Deck is open, it goes on moving until you open it again, which costs about a tenth of a processor core.

## Rules that would change (`AGENTS.md`)

> - Bridge gives a harness session one tool server of its own (helpers, ON-039), only through that session's launch parameters, never through a config file. It answers the harness's permission request for its
>   own tools itself. A helper starts only when the operator asked for it in their own words in that chat or allowed it on a card. A helper that reads files has no web access, and one with web access sees no files.
>   Bridge refuses whatever else a helper asks permission for, except the web searches of a web helper on Vibe. This is not auto-approve: it is one answer per request, and no other session gets it.
> - Pictures and models that are not original work go only into Bridge's data folder, as a look of the operator's own, never into the repository.

## Order

1. **Ask:** the first step of part A. Claude Code asks; models on Vibe and opencode answer.
2. **See:** the feed and the 2D view, including subagents and round tables, with the built-in look and looks of your own. This does not depend on step 1.
3. **Work:** the later step of part A, and the other harnesses as leads and helpers.
4. **3D.**

Getting the graphics chip back after Remote Desktop is a small change of its own and can come at any time.

Steps 2 and 3 can change places. Each gets its own plan.

## Testing

- The tool server against recorded requests from the harnesses, a wrong key, another chat's key, an old incarnation, a page's request, a large body, a repeated call. Permission, names and limits as plain functions, with
  the table of sentences.
- Sessions with the fake adapter as lead and helper: in time, over the wait, two at once, failed, stopped at each moment (while asking, opening, working, reporting) by Interrupt, "Send now", Stop, deletion and
  restart, a message queued meanwhile, card answered late, the same question twice.
- Live, small and in a scratch repo, before the first step is used every day (codex-a's three): what Claude Code does while it waits, with two questions at once, a queued message, Interrupt and compaction; each kind of helper on each
  harness, asked to do what it may not, with planted markers that must not turn up in a brief or a search; the table of sentences, with a file that tells the lead to start a helper (must show a card).
- The feed from recorded logs, among them a background round-table turn and a refused one. The drawing in the real window, with its cost measured.

## Risks

- **A pasted text that reads like a request** lets the lead ask a model you did name (above).
- **Any program running as the operator can read a chat's key** from a process's command line, as it can already read everything else of theirs.
- **Helpers cost memory.** One Codex session starts about 28 processes on this PC.
- **A helper sends what it reads to its provider,** as opening that chat by hand does. A web helper's searches can carry parts of its brief to the search service, but nothing else of yours.
- **Weak leads** may write poor briefs or trust a false report. Only GLM 5.3 was tried on that.
- **GLM on Vibe cannot search a folder by content.** Its lead has to name the files. DeepSeek on opencode can search, but not where a `.env` file lies, which is common in web projects. A search of Bridge's own, which leaves such files out, would solve both.
- **A helper on opencode can open the long outputs** that other opencode sessions on this PC left in opencode's own folder. opencode adds that rule after Bridge's, and it goes to the same provider.
- **A look with fixed places** reads well with a few agents and gets crowded with many. The built-in look has no such limit.
- **MCP support changes** with each harness's updates. A chat whose tool server does not connect works as today, without helpers.
