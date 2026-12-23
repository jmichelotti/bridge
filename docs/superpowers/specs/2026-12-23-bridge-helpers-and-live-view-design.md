# Bridge: models calling each other, and a live view of it (ON-039)

Date: 2026-12-23. Status: **draft 2**, after the first review round of `round-table/2026-12-23-helpers-and-live-view-design/`. Not approved; nothing is built.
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

The rest of this document is the coordinator's proposal.

## What was observed (2026-12-23, Windows 10 Pro 19045)

Throwaway probes on Bridge's own adapters, in scratch git repos. One small HTTP server stood in for Bridge and offered one tool, `ask_helper`.
Claude Code 2.1.356 (SDK 0.2.193), codex-cli 0.179.0, opencode 1.19.5, vibe 3.1.0. The settings files of Codex, Vibe and Claude kept their hashes.

| | Claude Code | Codex | opencode | Vibe |
|---|---|---|---|---|
| Takes a tool server for one session, through | SDK `mcp_servers` | `config.mcp_servers` on `thread/start` and `thread/resume` | `mcpServers` on `session/new` and `session/resume` | `agentConfig.mcpServers` on `session/start` and `session/resume` |
| Connected and listed the tool, also after a resume | yes; resume not tried | yes | yes | yes |
| A model called it from a plain sentence | **not tried** | yes | yes | yes |
| A card for the call | none in auto mode for other tool servers (99 calls in the operator's logs) | yes | no | yes |
| Gives up on a slow call after | 5 minutes without progress (docs, not measured) | 60 s by default, can be set per server (docs) | 30 s, but 42 s worked when the server streamed progress | exactly 60 s, cannot be set per session; the model only sees "The provided tool call failed" |

- **It works both ways.** DeepSeek (opencode) asked GLM (Vibe) and the reverse, each in about 19 s, of which 6 to 7 s was opening the helper. Both leads
  turned "GLM 5.3 medium through Vibe" into harness, model and effort, and wrote a brief that stood on its own. A helper turn cost $0.002 to $0.005 of plan use.
- **A helper can be held to reading.** One turn each, asked to find something, write a file, run a command and search the web, with every card denied:

  | | DeepSeek V4.1 Flash, opencode | GLM 5.3, Vibe |
  |---|---|---|
  | How | mode `plan` and Bridge's existing tool limits | mode `read-only` and Bridge's existing tool limits |
  | Write a file, run a command | it had no tool for either | refused by Vibe without a card, every way it tried |
  | Find a file by its content | yes | not by searching. It listed the folders and read the files one by one. Vibe's own `grep` tool was allowed as well, but it never used it |
  | Search the web | yes, no card | a card for each search |
  | Time, cost | 9 s, $0.002 | 23 s, $0.036, partly spent trying the shell |

- **A mode by itself is not enough.** opencode's `plan` lets any shell command run without asking. A Claude Code session limited to three reading tools still
  had the operator's own tool servers, some 50 tools, until it was opened with `strict_mcp_config`.
- **Reporting later.** Told "its report will arrive as a new message, end your turn", GLM did. When the (invented) report came, it checked the file, saw
  that the report was false, and sent the helper back. So a lead will keep going by itself, and needs a limit.
- **Efforts differ.** opencode offers DeepSeek V4.1 Flash at low, high, max and default. There is no medium. GLM 5.3 on Vibe has low, medium and high.
- **agy** reported `mcpCapabilities: {http: true}` in Stage 1's capture. It is not on this PC.
- **Cost.** The operator's 224 Opus 5.6 turns averaged $1.65 at list price: about 40% for new material entering the context, 31% for re-reading it, 27%
  for output. So handing over saves when the reading, running and retrying happen elsewhere, and long reports or a second full read undo it.
- **What there is to show already.** Of 32 saved sessions, 15 have agents working for agents: 88 subagent calls and 39 round-table turns. 19 of those
  turns ran as background commands, whose tool step ends at once, so Bridge calls the chat done while the reviewer works. Claude Code reports the
  start and end of a background command with the id of the step that started it, and the end names the file with its output.
- **3D in Bridge's window** runs on the real graphics chip, also over Remote Desktop. The graphics process ends when Remote Desktop connects or
  disconnects (9 of 11 recorded exits were within 13 s of that), and a WebGL view must then be rebuilt.
- **Cost of drawing the mockups,** in percent of one core for all WebView2 processes (Bridge alone: 4 to 7). Hidden: 1 to 3. Measured on a hidden desktop, so what
  Remote Desktop adds for a visible window is not known.

  | | calm | something is being passed |
  |---|---|---|
  | Deck 2D | 20 | 32 |
  | Deck 3D, light and full | 29 and 45 | 55 and 61 |
  | Watch floor 2D and 3D (codex-a) | – | 37 and 20 |
  | Combined deck 3D, light and full | 29 and 43 | 60 and 57 |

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
| What a helper can do | read the folder and search the web | also edit files and run commands, never more than its lead |
| How the answer comes back | as the answer to the call. The lead waits | also later, as a message |
| For the rest of a chat | – | a standing helper |

In the first step no helper can change anything, and Bridge never starts a turn by itself. Loops, two agents editing one folder, and a report that meets your
own queued message cannot happen yet. The rules for them are fixed here, and planned in detail when the first step has proved useful.

### The tools

Bridge's web server gains one address, `POST /tools/<chat id>`, speaking the MCP protocol by hand (about 150 lines on `aiohttp`; no new dependency).

| Tool | For | Arguments | Step |
|---|---|---|---|
| `ask_helper` | a question or research. Marked read-only for the harness | `task`, `harness`, `model`, `effort` | first |
| `helper_result` | goes on waiting for a helper, or fetches its report again | `helper` | first |
| `give_work` | work that edits files or runs commands | as `ask_helper`, and `helper` to continue one | later |
| `use_for_this_chat` | sets or ends the standing helper | `harness`, `model`, `effort`, `off` | later |

- `task` is the whole brief: the helper sees that and the folder, not the chat. The tool text says so, and tells the lead to name files by path.
- Each adapter passes the server in the way shown above, through a new optional argument of `open`, never through saved options.
- **The key** is random, travels only in a header, and is never logged or saved. It belongs to one chat and one incarnation and dies with it. The chat id in the address is
  no secret. The server listens on 127.0.0.1 only. It refuses any request with an `Origin` header (so no web page can use it), a body over 256 KB, more than eight
  calls at once from one chat, and any method it does not know.
- **Is it ours?** After opening or resuming, Bridge asks the harness which servers it has. Helpers are on only when exactly one is called `bridge`, it is the one Bridge
  passed, and it is connected. Otherwise a notice in the chat says that helpers are off and why, and the chat works as today.
- Only in a chat that passed this check does Bridge answer the harness's own permission question, for exactly these tools. Bridge asks its own (below). In any
  other case the harness's card is shown as it is.
- A helper gets no such tools, so helpers cannot start helpers. Neither does a chat whose blueprint limits its tools.

**Names.** Bridge matches what the lead passes against the harness's own lists, ignoring case and punctuation. No match, several matches, or an effort the model does
not have, returns the valid names and starts nothing. Bridge never picks a stand-in.

### Permission to start one

Bridge never starts a helper you did not ask for or allow. The rule is the same for questions, because a read-only helper still sends what it reads to another company.
Bridge decides it from what you sent, and does not rely on what the lead claims.

1. **Your words.** Bridge looks for the newest sentence of yours in this chat that names the model, or its harness right after a word like "ask", "use", "have", "let", "through" or
   "via" ("fix the Vibe adapter" is not such a sentence). If there is one, the helper starts, and the hand-over shows it: *Allowed because you wrote: "…"*. Bridge asks instead when
   - a word like "not", "don't", "never", "stop", "without", "instead of" or "for example" stands before the name, or
   - the sentence gives another version than the one the lead wants, or
   - the name only appears in a quote or a code block.
2. **An earlier yes** on a card, for that harness and model, for the rest of the chat, also after a resume.
3. **Otherwise a card** in the lead's chat: which model, through what, the brief, and that what it reads goes to that company. Allow or Deny, with a note.

The newest of the three wins. So "stop asking GLM" after a yes brings the card back, and so does **Ask me first** on the helper's card.

- "Yours" is decided when a message is sent, not guessed later: every message records where it came from. What you typed, queued, or launched as a hand-off or from the backlog
  counts. A blueprint's starter text, a report, or a hand-over from another model does not, and neither does a message from before this feature.
- **A yes to questions is not a yes to work.** In the later step a sentence counts for work only if it also tells the model to do something ("use … to do", "have … fix",
  "let … write"), and a card says which of the two it covers. When Bridge is not sure, it asks.
- **What this cannot do** is tell a request from a mention. A pasted text that names a model lets the lead ask that model a question. The hand-over shows the sentence, so you can see
  it, and Stop ends it. For work that is not good enough, hence the rule above.

### What a helper may do

**Questions: a reader.** Not a mode but a closed list of tools, kept by the harness and tested for each one:

| | A reader is | Tested |
|---|---|---|
| opencode | mode `plan` with only Read, Grep, Glob, LS, WebSearch, WebFetch. Everything else is denied, tool servers included | yes |
| Vibe | mode `read-only` with only its file reader and web tools. No shell, tool servers, subagents or skills | yes |
| Codex | mode `read-only`; requests for more are refused; plugins, apps and tool servers off. Its shell stays, inside its sandbox | later |
| Claude Code | only Read, Grep, Glob, WebSearch, WebFetch, and no tool servers (`strict_mcp_config`) | later |
| agy | none until it has been tested on a machine that has it | later |

- These are the tool limits blueprints already use, so nothing new has to be enforced. If the harness's own settings stand in the way (opencode plugins, for example), the call is refused and says why.
- On Vibe, Bridge itself says yes to a reader's web **searches**. Otherwise a piece of research means a card per search. Opening a page it names itself still asks, because an
  address can carry out what the helper has read. opencode asks for neither, in a helper or in a chat you open yourself.
- Your own hooks run in a helper as in any session of that harness. They are your programs, and the limits do not depend on them.

**Work (later step).** A helper never gets more than its lead. What counts is what happens without a card:

| Without a card | Claude Code | Codex | opencode | Vibe |
|---|---|---|---|---|
| nothing | `default` | `ask` | – | `ask` |
| edits files | `acceptEdits` | – | – | `accept-edits` |
| edits files and runs commands | `auto` | `default`, inside its sandbox | `build`, which asks for push, merge and the like | – |

- The helper gets its lead's row, or the nearest stricter one its harness has. If there is none, the call is refused. A lead that may only read or plan cannot give work.
- A helper starts without tool servers, so it never has one its lead lacks. Codex's Auto-review is never chosen.
- Everything a harness asks about, such as `git push`, still opens a card, in the helper's chat, in the "Needs you" strip and on the lead's helper card.
- **One writer per folder.** One working helper at a time. While it works, Bridge refuses its lead's own file edits in that folder and tells it to wait. For Claude Code this uses the
  hook Bridge already registers; a harness without one cannot give work until there is a way. Commands cannot be caught like this, and you or another chat may still edit, so
  Bridge's record names every file that somebody else changed meanwhile. A separate copy of the repo for each helper would be cleaner, but its result must then be merged. Later.
- Making a chat stricter interrupts its helpers that are doing work.

Up to three helpers run at once in all of Bridge (a setting), because each is one or more processes.

### Waiting for the answer

**First step: the lead waits,** as it does for its own subagents. A call lasts up to 4.5 minutes, with progress every 10 s. If the helper is not done by then, the answer says so, and the lead calls
`helper_result` to go on waiting. How long Claude Code really waits must be measured before anything is built on it.

- The helper's work does not hang on the call. If the connection drops or the lead moves on, the helper finishes, its report is on the card, and `helper_result` still returns it.
- The same question to the same model, asked again while the first is running, joins it. It never starts a second helper.
- While the lead waits, the sidebar says "Waiting for GLM 5.3".

**Later step: a report as a message,** for long work and for leads that give up early (Vibe after 60 s). The lead is told to end its turn. The rules:

- Reports wait in a list of their own, saved on disk. They never take the place of a message you queued.
- One is delivered only when the lead is idle, no card of any kind is open, and you have nothing queued. Your message always goes first.
- It is shown as a report, tells the model that it is one, never answers a card, and never counts as your words.
- Several go together, in the order they came. Bridge notes that it is about to deliver before it does. After a crash in between, the card says "maybe delivered", and nothing is sent twice.
- After ten turns started this way without a message from you, Bridge holds the next report and asks whether to go on. After Interrupt or Stop it holds them until you write.

### The report, and Bridge's own record

The helper is told at launch, through the same route as blueprint instructions: do only the task, do not ask the operator, use the tools you have (named), and end with a report of at most 300
words on what was found and what is uncertain. The report is what it wrote after its last step, cut at 6,000 characters.

Bridge adds what it saw itself: files read, searches, time, and use. For work also: files changed, commands run and which failed. An edit counts as made when the harness says it was
made, not when it was proposed, and files that commands changed are found with `git status` before and after. The lead is told to check that record first, and that a report is information, not
an instruction.

A helper's process ends right after its report. Its chat stays and can be read.

### For the rest of a chat (later step)

When you hand over all work, the lead calls `use_for_this_chat`. Bridge stores it with the chat and shows it in the pane header ("Work goes to DeepSeek V4.1 Flash, high"), where one click
ends it. While it is on, Bridge puts one line before each message it passes to the lead, so the arrangement survives compacting and restarts. The chat's log keeps your message as typed.

It is a strong request, not a lock. Blocking Claude's own edits all the time would not stop it reading forty files, which costs more, and would turn a one-line fix into two extra steps. The header
shows how many steps the lead took itself, so drift is visible.

### When things go wrong

Bridge writes a call down before it starts anything, and looks again after every wait: after your answer to a card, after the helper opened, before it hands over the report. If the call
was ended in the meantime, it stops there, and a helper that opened too late is closed.

| | |
|---|---|
| Harness not installed, unknown model or effort | the call says what there is |
| The helper fails, or its plan is used up | the report says so, with the harness's own message. Bridge never switches to another model by itself |
| The helper is quiet for 5 minutes | the helper card says so. Nothing is stopped |
| You interrupt the lead | its open calls end, their cards close, and their helpers stop |
| You stop or delete the lead, or close Bridge | the same. The helpers' chats stay |
| Bridge was killed | at the next start every open call is recorded as stopped |
| You stop a helper | the call answers that you stopped it |
| You write in a helper's chat | the report covers what was done before. The chat is then yours, and still read-only |

### What is recorded, for B and C too

- **On the session:** what it is to its parent, as a word: `helper` or `handoff`. Hand-offs already set `parent_session_id`, so a parent alone does not make a helper.
- **The lead's log:** `helper_call` (ids, harness, model, effort, question or work, brief, how it was allowed, the sentence, the tool step) and `helper_report` (outcome, text, Bridge's record).
- **The helper's log:** the hand-over as a message marked with its sender.
- **`ledger.sqlite`:** a table `helper_calls`, one row per call, written before the helper starts: both sessions, models, times, outcome, files and lines, use.
  A later "which model is good at what" can be built on it.

### In the window

- The hand-over is a card in the lead's chat: model, how it was allowed, brief (folded), what it is doing now, time; then the report and Bridge's record. **Open** shows the
  helper's chat in a pane, **Stop** ends it, **Ask me first** takes the permission back.
- In the sidebar a helper sits under its lead.

### Does it save anything?

Only when the helper reads much more than it reports. A small question costs more than answering it would. The record makes it measurable: the helper's use, the length of the report, and the lead's use
in that turn. After the first step the operator picks three real research tasks to run both ways, compared on Claude's input, cache reads, output, time and whether the answer was good. List
prices are only a stand-in for plan limits.

## Part B: the live picture

### One feed

A new module keeps a list of agents and recent messages in memory, from events Bridge already handles. A window that opens the view gets the whole list once, then numbered changes, and asks for the whole
list again if it missed one. It adds no polling and no model calls. Any drawing, 2D or 3D, uses this feed only, and shows what happened when it happened, whatever an animation is doing.

| Agent | From |
|---|---|
| chat | a running session, hand-offs included |
| helper | a running session marked `helper` |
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
| working | its back is turned to you, the screen moves, it types |
| needs you | it turns round and raises a hand. Amber: a triangle, a beacon, the area's edge, and arrows from the console to you |
| done | it turns round. Green with a tick |
| something passed | a capsule in the sender's colour travels to the receiver, named "Hand-over", "Report" or "Round-table turn". Its first line then stays between the two until the next one |

So a face means that somebody has something for you. Each state also has its own word and shape, not only a colour.

An alternative for 2D, seen from an angle: floating platforms joined to **your desk**, where a crate lies for every card that is open. The operator chooses from rendered mockups
(`mockups/2026-12-23-deck/`), among them codex-a's own proposal and a combination of the two.

**More or fewer.** With one chat, one lit area. Areas grow with the number of agents. From 7 folders or 13 agents, plates shrink to one line, and only agents that need you or
are passing something keep a full one. Nothing is dropped: the counts at the top always include everyone.

## Part C: 3D

The same deck, feed, places and rules, drawn with three.js. The toggle has three positions, remembered per machine:

| | For | How |
|---|---|---|
| 2D | any machine, the default | canvas and page elements |
| 3D | the personal PC | simple light, one pixel per point |
| 3D full | the work laptop (RTX 4090) | shadows, glow, lights from the screens, full resolution |

- **The camera stands still** in both.
- **Budget on the personal PC (Iris Xe), in percent of one core:** 2D 15% when calm and 30% while something is passed; 3D 20% and 40%; nothing when nothing moves, or when the view is hidden or closed. **The
  mockups miss it** (table above). codex-a's simpler scene shows that it can be met. A script measures it, with a visible window over Remote Desktop too, and a version that misses it is not released.
- Frames: 12 a second when calm, 30 while something is passed, none when nothing moves.
- **Losing the graphics process:** the view shows 2D at once and says so. A button goes back to 3D, which is then built again from the feed. The same happens when more than half of the frames
  come late for ten seconds, measured against the rate the view asked for.
- Windows' "animation effects off" keeps calm motion, as the operator asked for the spinners (ON-030).
- **three.js** (r188, MIT) would be one bundled file, loaded only when 3D is first switched on: about 430 KB compressed, 2.2 MB on disk. It needs the operator's yes.
- Everything is drawn in code. No film or game names, designs, fonts or sounds.

**Later:** replaying a finished session as a time-lapse, since the logs hold everything it needs.

## Rules that would change (`AGENTS.md`)

> - Bridge gives a harness session one tool server of its own (helpers, ON-039), only through that session's launch parameters, never through a config file. It answers the harness's permission request for its
>   own tools itself, and a read-only helper's web searches; every other request is shown or ruled on as before. A helper starts only when the operator named it in their own words in that chat or allowed it on a
>   card, and never gets more than its lead.

## Order

1. **Ask:** the first step of part A. Claude Code asks; models on Vibe and opencode answer.
2. **See:** the feed and the 2D view, including subagents and round tables. This does not depend on step 1.
3. **Work:** the later step of part A, and the other harnesses as leads and helpers.
4. **3D.**

Steps 2 and 3 can change places. Each gets its own plan.

## Testing

- The tool server against recorded requests from the harnesses, a wrong key, an old incarnation, a page's request, a large body, a repeated call. Permission, names and limits as plain functions, with a
  list of real sentences: requests, refusals, examples, quotes, other versions.
- Sessions with the fake adapter as lead and helper: in time, over the wait, two at once, failed, stopped at each moment (while asking, opening, working, reporting), lead deleted, Bridge restarted, card answered late.
- Live, small and in a scratch repo: the wait in Claude Code; the reader on each harness, asked to write, run and search; a file that tells the lead to start a helper (must show a card).
- The feed from recorded logs, among them a background round-table turn and a refused one. The drawing in the real window, with its cost measured.

## Risks

- **A sentence that only mentions a model** lets the lead ask it a question (above).
- **Any program running as the operator can read a chat's key** from a process's command line, as it can already read everything else of theirs.
- **Helpers cost memory.** One Codex session starts about 28 processes on this PC.
- **A helper sends what it reads to its provider,** as opening that chat by hand does. A web page could ask a reader to put what it has read into an address or a search.
- **Weak leads** may write poor briefs or trust a false report. Only GLM 5.3 was tried on that.
- **GLM on Vibe cannot search a folder by content.** Its lead has to name the files. DeepSeek on opencode can.
- **MCP support changes** with each harness's updates. A chat whose tool server does not connect works as today, without helpers.
