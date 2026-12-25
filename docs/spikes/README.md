# Spike material (2026-12-11)

Throwaway scripts and captures from the spikes described in
`docs/superpowers/specs/2026-12-11-bridge-design.md`. Reference only: not product code, no tests.

- `agy-acp/acp_probe2.py`: drives `agy acp` over stdio (agy 1.5.29). Arguments after the repo
  path are prompts; `@call:<method>=<json>` makes a raw call, `@deny:` answers a permission
  request with deny, `@cancel:` cancels the turn after 5 s, `@img:` attaches `red.png`.
  Running it spends agy tokens: operator's yes first.
- `agy-acp/wire.jsonl`: every JSON-RPC line sent (`dir: out`) and received (`dir: in`) during
  the spikes, in order. Use it to build `tests/fixtures/agy/` (plan Task 10, step 1).
  Note: one prompt in it reads `C:/Program Files/Git/plan ...`; that was Git Bash rewriting
  `/plan`. The later, correct `/plan` run is at the end of the file.
- `claude-sdk/probe.py`, `probe2.py`: drive Claude Code through claude-agent-sdk 0.2.193. They
  print a summary only; no raw capture was kept (plan Task 9, step 1 records fixtures).

## Helpers (2026-12-23)

For `docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md` (ON-039).

- `helpers/mcp-requests-2026-12-23.jsonl`: one example of each request that Claude Code 2.1.356, codex-cli 0.179.0, opencode 1.19.5 and vibe 3.1.0 sent to a tool server given to them for one
  session. Sanitised: the key is `KEY`, ids are zeros, the scratch path is `C:\scratch\work`. Claude Code's `tools/call` is missing, because no Claude model was asked.
- `helpers/claude_wait.py`: how long Claude Code waits for an answer from Bridge's tool server, and what it does on Interrupt. Seven short turns with Haiku, about $0.05 at list price.
- `helpers/limits_live.py`: the limits of a helper against the real Vibe and opencode, from `bridge`'s own launch parameters. Run it again after an update of either; it uses a few cents of their plans.

For the same design, "Work: the smaller version (2026-12-24)":

- `helpers/worker_rights.py`: what Claude Code, Codex, opencode and Vibe let a model do without a card, seen by what happened on disk. A few cents with the cheap models it names.
- `helpers/worker_rule.py`: a prototype of the rule for a worker's commands, and its verdict on `helpers/worker-commands.jsonl`: 338 commands that DeepSeek V4.1 Flash and GLM 5.3 ran in nine pieces of work on this repository, up to 3,000 characters each, with neutral paths. Costs nothing.
- `helpers/work_live.py`: a worker on the real opencode, held by Bridge's own adapter and answered by `bridge/worker_rules.py`: what it may not do, what it sees of a `.env`, how it goes on after a refusal, and what is left when it is closed. Run it again after an update of opencode; $0.01 of the Go plan.
- `helpers/worker_chat.py`: a Claude chat with a standing worker whose reports come as messages, with a stand-in for the thing. About $0.90 of Claude at list price.
- `helpers/work_window_live.py`: the built thing in a Bridge window of its own with the real harnesses, while a program follows the Deck. `ends` (Interrupt, Stop, a check that cannot pass, a restart; Haiku, $0.01), `review` (a piece with a reviewer; Haiku, $0.01), `setting` (a worker for new chats; $0.30) and `chat` (the long one with Opus; $1.20). Run `ends` and `review` again after an update of opencode.

## The Deck (2026-12-23)

For the same design, "The deck, as built".

- `deck/claude_background.py`: what Claude Code 2.1.356 says when a command or a subagent runs in the background: `task_started`, `background_tasks_changed` and `task_notification`. One turn with Haiku, about $0.03 at list price. A cleaned capture is `tests/fixtures/claude/background_tasks.jsonl`; `moved_to_background.jsonl` beside it is the same for a command that ran past its time limit.
- `deck/deck_cost.py`: what the deck costs in percent of one core, with the built-in look or one of your own. A sandboxed window with a made-up list; no harness and no model.

## opencode ACP spike (2026-12-20)

For `docs/superpowers/specs/2026-12-20-bridge-opencode-design.md` (ON-024). opencode 1.19.5,
`opencode acp`, OpenCode Go subscription, mostly `opencode-go/deepseek-v4.1-flash` at effort
`low`, in a scratch git repo outside this repo. The spike used about $0.02 of Go usage in total.

- `opencode-acp/oc_probe.py`: drives `opencode acp` over stdio and logs every JSON-RPC line.
  Arguments after the repo path and output file are steps: a prompt, `@deny:`, `@always:`,
  `@cancel:N:`, `@hold:N:` (leave permission requests open, cancel, then answer them
  `cancelled`), `@img:` (attaches `red.png`), `@call:<method>=<json>`, `@wait:N`; `--load SID`
  loads a session in place of `session/new`. Set `OC_EXE` to the real `opencode.exe` to skip the
  npm `.cmd` shim, and `MSYS_NO_PATHCONV=1` in Git Bash so `/compact` is not rewritten.
- `opencode-acp/wire-*.jsonl`: the captures, one file per run, in run order (`dir: out` sent,
  `dir: in` received). Sanitised for the public repo: the scratch path is shown as
  `C:\Users\user\scratch\oc-spike`, and each `available_commands_update` list is trimmed to a
  few generic entries (the live list had 27, mostly the operator's own skills).
  `wire-05` contains a prompt reading `C:/Program Files/Git/compact`: that was Git Bash rewriting
  `/compact`; the real `/compact` run is `wire-06`.
  `wire-11a`/`-11b`/`-12` (blueprint delivery) were run with `OPENCODE_CONFIG_CONTENT` set:
  `wire-11b` with an inline `agent.bridge-bp-test`, and `wire-12` with `instructions` pointing at
  a scratch file holding a `BLUEPRINT-MARKER` line, plus `permission.edit: deny`.
  `wire-13` (outside-folder deletes via `rm`, PowerShell `Remove-Item` and `cmd /c del`, all
  answered Reject) and `wire-14`/`-14b` (tool removal through `permission` denies, against a
  control) were run during the round table `round-table/2026-12-20-opencode-harness-design/`.
  `wire-13`'s prompts carry a stray trailing ` .`, a mistake that made the PowerShell and cmd
  commands fail; see the design's spike section.
