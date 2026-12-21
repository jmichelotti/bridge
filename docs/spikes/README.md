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
