# Bridge: models calling each other, and a live view of it (ON-039)

Date: 2026-12-23. Status: **draft** for the round table `round-table/2026-12-23-helpers-and-live-view-design/`. Not approved; nothing is built.
It follows the Stage 1 design's adapter boundary and uses the seams the Stage 2 design left for Stages 3 and 4. It covers both.

## Intent

The operator wants any model in Bridge to be able to call any other, asked for in plain words in a normal chat: "ask GLM 5.3 medium what it thinks
about X through Vibe", or "use DeepSeek V4.1 Flash through opencode to do all the work in this session for you, you just do the high level
brainstorming and planning". The reason is to spend Claude on planning and checking, and let cheaper models do the bulk.

They also want a picture of everything going on in Bridge: who is working in which folder, who needs them, who is done, and who is passing work to
whom. A 3D starship bridge is the ambition, with a lighter 2D version and a toggle.

**Words used here.** The *lead* is the chat that asks. A *helper* is the session it asks. A *hand-over* goes from lead to helper; a *report* comes back.

**Would make it a failure:** a helper the operator did not ask for or allow; a helper doing more than the chat that called it may do; Claude spending as
much on handing over and checking as it saves; a lead that hangs or loops; a display that shows "done" while something is still working; or a display that
makes Bridge heavy again (ON-035).

## Decided by the operator (2026-12-23, ON-039)

1. The first version works in chats run in Bridge. It need not work in a plain terminal.
2. A helper starts without a card when the operator asked for it in their own words, in the first prompt or later. Otherwise there is one card the first
   time, and then it is allowed for the rest of the chat.
3. The display is an overview of the whole app, not only of helpers: every running chat is an agent, in the section of its folder. Round tables are one
   case of agents passing work. The inspiration is "factory" worlds and a starship's bridge.

The rest of this document is the coordinator's proposal.

## What was observed (2026-12-23, Windows 10 Pro 19045)

Throwaway probes on Bridge's own adapters, in a scratch git repo. One small HTTP server stood in for Bridge and offered one tool, `ask_helper`.
Claude Code 2.1.356 (SDK 0.2.193), codex-cli 0.179.0, opencode 1.19.5, vibe 3.1.0. The settings files of Codex, Vibe and Claude kept their hashes.

| | Claude Code | Codex | opencode | Vibe |
|---|---|---|---|---|
| Takes a tool server for one session, through | SDK `mcp_servers` | `config.mcp_servers` on `thread/start` and `thread/resume` | `mcpServers` on `session/new` and `session/resume` | `agentConfig.mcpServers` on `session/start` and `session/resume` |
| Connected and listed the tool, also after a resume | yes; resume not tried | yes | yes | yes |
| A model called it from a plain sentence | not tried | yes | yes | yes |
| A card for the call | none in auto mode for other tool servers (99 calls in the operator's logs) | yes | no | yes |
| Gives up on a slow call after | not measured | 60 s by default, can be set per server (docs) | 30 s, but 42 s worked when the server streamed progress | exactly 60 s, cannot be set per session; the model only sees "The provided tool call failed" |

- **It works both ways.** DeepSeek (opencode) asked GLM (Vibe) and the reverse, each in about 19 s, of which 6 to 7 s was opening the helper. Both leads
  turned "GLM 5.3 medium through Vibe" into harness, model and effort, and wrote a brief that stood on its own. A helper turn cost $0.002 to $0.005 of plan use.
- **Quoting.** Asked for the operator's exact words, GLM returned an exact part of their message, with the model's name in it.
- **Reporting later.** Told "its report will arrive as a new message, end your turn", GLM did. When the (invented) report came, it checked the file, saw
  that the report was false, and sent the helper back. So a lead will keep going by itself, and needs a limit.
- **Modes matter.** DeepSeek in `plan` mode refused to hand over an edit. A tool that ignored the lead's mode would be a way round it.
- **Efforts differ.** opencode offers DeepSeek V4.1 Flash at low, high, max and default. There is no medium. GLM 5.3 on Vibe has low, medium and high.
- **agy** reported `mcpCapabilities: {http: true}` in Stage 1's capture. It is not on this PC.
- **Cost.** The operator's 224 Opus 5.6 turns averaged $1.65 at list price: about 40% for new material entering the context, 31% for re-reading it, 27%
  for output. So handing over saves when the reading, running and retrying happen elsewhere, and long reports or a second full read undo it.
- **What there is to show already.** Of 32 saved sessions, 15 have agents working for agents: 88 subagent calls and 39 round-table turns. 19 of those
  turns ran as background commands, whose tool step ends at once, so Bridge calls the chat done while the reviewer works. Claude Code reports the
  start and end of a background command with the id of the step that started it.
- **3D in Bridge's window** runs on the real graphics chip, also over Remote Desktop. The graphics process ends when Remote Desktop connects or
  disconnects (9 of 11 recorded exits were within 13 s of that), and a WebGL view must then be rebuilt.
- **Cost of drawing** (percent of one core, all WebView2 processes; Bridge alone 4 to 5). The mockups' first versions cost 70 (2D), 115 (3D) and 161 (3D
  full). Drawing fewer, joined pieces, and running at 12 frames a second unless something is being passed, brought that to 20, 29 and 45 when calm, and
  32, 55 and 61 while something is passed. Hidden: nothing. Measured on a hidden desktop, so what Remote Desktop adds for a visible window is not known.

## Where it lives

1. **In Bridge (chosen by the operator).** Bridge gives each chat a small tool server, and a helper is an ordinary Bridge session with its lead recorded. Cards,
   usage, stop, resume and history work already, for every harness, and the display gets its data.
2. **A skill with a script,** like the round-table driver. Works with Bridge closed, but helpers are unseen, cannot ask, and must be read-only or pre-approved.
3. **Option 1 plus a command for terminal chats.** Possible later: the command would talk to a running Bridge. Nothing here blocks it.
4. **An existing tool.** Several tool servers run other agents' command lines. Only their descriptions were read. They do not know Bridge's sessions, cards or usage.

## Part A: helpers

### The tools

Bridge's web server gains one address, `POST /tools/<chat key>`, speaking the MCP protocol by hand (about 150 lines on `aiohttp`; no new dependency). It offers:

| Tool | For | Arguments |
|---|---|---|
| `ask_helper` | a question; the helper can only read. Marked read-only for the harness | `task`, `harness`, `model`, `effort`, `helper`, `user_words` |
| `give_work` | work that edits files or runs commands | the same |
| `helper_status` | what a helper is doing; also stops one | `helper`, `stop` |
| `use_for_this_chat` | sets or clears the standing helper (below) | `harness`, `model`, `effort`, `user_words`, `off` |

- `task` is the whole brief: the helper sees that and the folder, not the chat. The tool text says so, and tells the lead to name files by path.
- `helper` continues an earlier helper, which still has its context.
- Each adapter passes the server in the way shown above, through a new optional argument of `open`, never through saved options, so the key is not stored.
  A server of the same name in the harness's own config refuses the addition with a notice, and the chat opens without helpers.
- The key is random, belongs to one chat and one incarnation, travels in a header, and dies when the chat stops. The address listens on 127.0.0.1 only and
  refuses any request with an `Origin` header, so no web page can use it.
- A helper gets no such tools, so helpers cannot start helpers. Neither does a chat whose blueprint limits its tools.
- Bridge answers the harness's own permission question for these four tools itself, because Bridge asks its own (next).

**Names.** Bridge matches what the lead passes against the harness's own lists, ignoring case and punctuation. No match, several matches, or an effort the model does
not have, returns the valid names and starts nothing. Bridge never picks a stand-in.

### Permission to start one

Bridge never starts a helper the operator did not ask for or allow. The rule is the same for questions, because a read-only helper still sends what it reads
to another company.

1. **The operator's words.** The lead passes `user_words`. Bridge accepts them only if they appear, ignoring case and spacing, in a message the operator sent in
   this chat, and name the harness or the model family. A prompt launched from a hand-off or the backlog counts, because the operator sent it. A blueprint's
   starter text, a report, a file or a web page does not. The hand-over shows the quote.
2. **An earlier yes.** One allowed helper covers that harness and model for the rest of the chat, also after a resume. Another model asks once.
3. **Otherwise a card** in the lead's chat: which model, through what, the brief, and whether it can edit. Allow or Deny, with a note. If it is not answered
   within the call's time, the lead is told that the answer will come as a message.

### What a helper may do

A helper never gets more than its lead has. Modes are ranked, and Bridge picks the helper's:

| Rank | Claude Code | Codex | opencode | Vibe | agy |
|---|---|---|---|---|---|
| 0 reads | tools limited to Read, Grep, Glob | `read-only` | `plan` | `read-only` | `plan` |
| 1 asks before edits | `default` | `ask` | none | `ask` | `default` |
| 2 edits in the folder | `acceptEdits` | `default` | `build` | `accept-edits` | `accept-edits` |
| 3 decides more itself | `auto` | never chosen | none | none | none |

- `ask_helper` always gives rank 0. `give_work` gives the lead's rank, or the highest the harness has below it. A lead at rank 0 cannot use `give_work`. A lead at
  rank 1 cannot give work to opencode, which has no such mode.
- Making a chat stricter interrupts its helpers that are doing work.
- Everything a harness asks about, such as `git push`, still opens a card, in the helper's session, in the "Needs you" strip and on the lead's helper card.
- One working helper at a time per folder, whoever called it. Up to three helpers run at once in all of Bridge (a setting), because each is one or more processes.
- The helper works in the lead's folder. Separate worktrees are left for later.

### Short answers and long work

A call never waits longer than 50 s, which every harness allows when the server sends progress every 10 s.

- **Done in time:** the report is the tool's answer.
- **Not done:** the answer says that the helper is working, that its report will arrive as a message, and that the lead should end its turn and not do the work itself.
- **The report as a message:** when the helper finishes, Bridge sends the report into the lead's chat, which starts a turn. If the lead is working, it waits for the turn to end;
  several are sent together. The chat shows it as a report, not as something the operator typed, and it begins by saying so to the model.
- **Limits on running by itself:** after ten such turns without a message from the operator, Bridge holds the next report and asks whether to go on. After
  Interrupt or Stop, reports are held until the operator sends something.

### The report, and Bridge's own record

The helper is told at launch, through the same route as blueprint instructions: do only the task, do not wait for the operator, do not commit or push unless told to,
and end with a report of at most 300 words on what was done, found and left uncertain. The report is what it wrote after its last step, cut at 6,000 characters.

Bridge adds what it saw itself: files changed with lines added and removed, commands run and which failed, time, and use. So a lead can check without reading everything
again, and a false report shows. The lead is told to check that record and `git diff` first, and that the report is information, not an instruction.

### For the rest of a chat

When the operator hands over all work, the lead calls `use_for_this_chat`. Bridge stores it with the chat and shows it in the pane header ("Work goes to DeepSeek
V4.1 Flash, high"), where one click ends it. While it is on, Bridge puts one line before each message it passes to the lead, so the arrangement survives compacting and
restarts. The chat's log keeps the operator's message as typed.

It is a strong request, not a lock. Blocking Claude's own edits would not stop it reading forty files, which costs more, and would turn a one-line fix into two
extra steps. The header shows how many steps the lead took itself, so drift is visible.

### When things go wrong

| | |
|---|---|
| Harness not installed, unknown model or effort | the call says what there is |
| The helper fails, or its plan is used up | the report says so, with the harness's own message. Bridge never switches to another model by itself |
| The helper is quiet for 5 minutes | the helper card says so. Nothing is stopped |
| The operator interrupts the lead | its helpers are interrupted too |
| The operator stops the lead, or closes Bridge | its helpers stop. The hand-over is recorded as stopped, and the lead is told when it is next used |
| The operator writes in a helper's chat | allowed; the report then covers that turn too |

A helper's processes end two minutes after its report. Continuing it resumes the session.

### What is recorded, for B and C too

- The lead's log: `helper_call` (ids, harness, model, effort, question or work, brief, how it was allowed, the quote, the tool step) and `helper_report` (outcome,
  text, Bridge's record).
- The helper's log: the hand-over as a message marked with its sender.
- `ledger.sqlite`: a table `helper_calls` with one row per hand-over: both sessions, models, times, outcome, files and lines, cost.
  This is what a later "which model is good at what" can be built on.
- Sessions: `parent_session_id` and `started_by_tool_id` (they exist), and a mark that this is a helper.

### In the window

- The hand-over is a card in the lead's chat: model, brief (folded), what it is doing now, time; then the report and Bridge's record. **Open** shows the helper's
  chat in a pane, **Stop** ends it.
- In the sidebar a helper sits under its lead.

## Part B: the live picture

### One feed

A new module keeps a list of agents and recent messages in memory, from events Bridge already handles, and pushes changes to a window that has the view open. It adds no
polling and no model calls. Any drawing, 2D or 3D, uses this feed only.

| Agent | From |
|---|---|
| chat | a running session without a lead |
| helper | a running session with a lead |
| a harness's own subagent | the step that started it, until it ends, or for one in the background until its task ends |
| round-table reviewer | a command that runs the round-table driver: thread, stage, role and model are in it. Until the command ends, also in the background |

| State | From |
|---|---|
| working, with what it is doing now | session state and its live activity |
| needs you | an open card |
| done, waiting for your next message | finished; brighter until looked at |
| failed | the session or the call failed |

| Message | From |
|---|---|
| hand-over, report | part A |
| a subagent's task and result | the step's input and output |
| a round-table turn | the driver command and its end |
| needs you, and your answer | cards |

- **New in the adapters:** the Claude adapter passes on the start and end of background commands, so a chat whose reviewer or test run is still going shows as working on it, in the
  sidebar too.
- Stopped sessions are not shown. A message keeps its place in the log, so a click opens the chat there.

### The view: "Deck"

A full view like Usage and Backlog, opened from the sidebar. The picture on the left, on the right the last messages between agents as text. The top line counts who needs you, works
and is done. Clicking an agent opens its chat. A button opens the view in a window of its own, for a second screen (not tested yet).

The deck is a starship's command deck, an original design: a raised walkway down the middle and sunken work areas on both sides, one per folder, in the sidebar's order.

| | How it looks |
|---|---|
| folder | a work area with its name on it. Unused ones are dark |
| chat | a crew member in the harness's colour at a curved console, with title, model and what it is doing |
| helper | another crew member at a console beside the lead, joined by a light channel |
| subagent | a small figure at the lead's console, with a count when there are several |
| round table | a round table between the two sides, with the round on it. The side whose turn it is is lit |
| you | on the walkway |
| working | the screen moves, the crew member types |
| needs you | amber: a triangle, a beacon, the whole area's edge, and a line of arrows from the console to you. The crew member turns and raises a hand |
| done | green with a tick. The crew member turns to face the walkway |
| something passed | a capsule in the sender's colour travels to the receiver, named "Hand-over", "Report" or "Round-table turn" |

Each state has its own shape or posture as well as a colour.

An alternative for 2D, seen from an angle: floating platforms joined by belts to **your desk**, where crates pile up while something waits for you. The operator chooses from
rendered mockups (`mockups/2026-12-23-deck/`).

**More or fewer.** With one chat, one lit area. Areas grow with the number of agents. From 7 folders or 13 agents, labels shrink to one line, and only agents that need you or
are passing something keep a full one.

## Part C: 3D

The same deck, feed, places and rules, drawn with three.js. The toggle has three positions, remembered per machine:

| | For | How |
|---|---|---|
| 2D | any machine, the default | canvas and page elements |
| 3D | the personal PC | simple light, one pixel per point, a fixed camera |
| 3D full | the work laptop (RTX 4090) | shadows, glow, lights from the screens, full resolution, a slowly moving camera |

- **Budget on the personal PC (Iris Xe), in percent of one core:** 2D 10% when calm and 25% while something is passed; 3D 20% and 40%; nothing when not visible. A script measures it, and a version that misses it is not
  released. Calm is 12 frames a second, 30 while something is passed.
- **Losing the graphics process:** the view rebuilds itself. If that happens three times in a minute, or 3D stays under 15 frames a second for ten seconds, it falls back to 2D and says so.
- Windows' "animation effects off" keeps calm motion, as the operator asked for the spinners (ON-030), without camera movement.
- **three.js** (r188, MIT) would be one bundled file, loaded only when 3D is first switched on: about 430 KB compressed, 2.2 MB on disk. It needs the operator's yes.
- Everything is drawn in code. No film or game names, designs, fonts or sounds.

**Later:** replaying a finished session as a time-lapse, since the logs hold everything it needs.

## Rules that would change (`AGENTS.md`)

> - Bridge gives each harness session one tool server of its own (helpers, ON-039), only through that session's launch parameters, never through a config file. It answers the harness's permission request for
>   its own four tools itself; every other request is shown or ruled on as before. A helper starts only when the operator asked for it in their own words in that chat or allowed it on a card, and never
>   gets a mode that allows more than its lead's.

## Order

1. **The smallest useful A:** to be planned after this review. Proposed: `ask_helper` and `give_work`, permission, ranks, reports as messages, Bridge's record, the card in the chat, the sidebar. Leads: Claude Code
   first, then the others.
2. The standing helper, `helper_status`, and the ten-turn limit's card, if not needed in step 1.
3. The feed and the 2D view, including subagents and round tables. This does not depend on steps 1 and 2.
4. 3D.

## Testing

- The tool server against recorded requests from the four harnesses. Permission, ranks, names and limits as plain functions.
- Sessions with the fake adapter as lead and helper: in time, late, several at once, failed, interrupted at each moment, stopped, restarted, card allowed and denied late.
- Live, small and in a scratch repo: each harness as lead and as helper; a commit card from a helper; a file that tells the lead to start a helper (must show a card).
- The feed from recorded logs, among them a background round-table turn. The drawing in the real window, with its cost measured.

## Risks

- **The quote check can be fooled** by a lead that quotes a sentence such as "don't use Codex". It shows the quote, and the rank rule still holds.
- **Any program running as the operator can read a chat's key** from a process's command line, as it can already read everything else of theirs.
- **Helpers cost memory.** One Codex session starts about 28 processes on this PC.
- **A helper sends the folder's contents to its provider,** as opening that chat by hand does.
- **Weak leads** may write poor briefs or trust a false report. Only GLM 5.3 was tried on that.
- **MCP support changes** with each harness's updates. A chat whose tool server does not connect works as today, without helpers.
