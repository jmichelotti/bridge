# Codex usage tracking: design (ON-032)

**Status:** approved by the operator in chat, 2026-12-22 (design, live lookup and rule change).

## Why

A round table runs Claude in Bridge, and Claude runs `codex exec` as a shell command. Bridge
records the Claude half and never sees the Codex half. The operator wants the Usage tab and the
statusline to be right for that work, and to see how much Codex allowance is left.

## What was observed (codex-cli 0.179.0, Windows 10, 2026-12-22)

- The 2026-12-21 design round table: Bridge's $12.48 for Claude equals the transcript's $12.48.
  Codex used 493,492 tokens in two turns (about $1.02 at list price) and Bridge recorded nothing.
- Codex writes one log per session under `<codex home>/sessions/YYYY/MM/DD/rollout-*.jsonl`. After
  about a week it compresses them to `.jsonl.zst`. Python 3.12 and 3.13 cannot read zstd without a
  new package; Python 3.14 can (`compression.zstd`).
- `turn_context` gives the model, effort and `turn_id`. Each `token_count` event gives
  `last_token_usage`, a running `total_token_usage`, and `rate_limits`. Over all 273 logs, the
  per-request figures added up to the running total once events repeating the same total were
  skipped. A subagent's log has two `session_meta` records (its own first, then its parent's) and
  does not repeat the parent's token events.
- `input_tokens` includes cached tokens; `output_tokens` includes reasoning tokens.
- `codex app-server` answers `account/rateLimits/read` in about half a second without a model turn:
  percent used, window length and reset time for the 5-hour and weekly windows.
  `account/usage/read` returned no cost for this account (Plus).
- A Claude session started in Bridge and continued in a terminal keeps its id, so the month scan
  skips all of it. Its records carry `entrypoint`: `sdk-py` for Bridge, `cli` for the terminal.
  One session on 2026-12-22 was short by $4.33.

## Goals

- Every Codex turn on this PC, however it was started, appears in the Usage tab under harness
  `codex`, by model and by folder, without changing how round tables are run.
- Codex dollars are list-price estimates marked as plan usage. They never enter Known Spend, the
  today label or the monthly cap.
- The statusline shows `codex: 5h 89% left · wk 85% left · ~$38.30`, reset times on hover, amber at
  30% left or less and red at 10% or less.
- December's compressed logs are imported once.
- The terminal part of a Claude session that Bridge also ran counts in Claude's month.
- Nothing changes on a machine without `codex`.

**Not goals:** running Codex sessions in Bridge; Codex use on other machines (the limits cover the
whole account, the tokens only this PC); linking a Codex turn to the Claude session that started it;
adding terminal Claude use to the Usage tab's tables; using the free limit reset.

**Would make it a failure:** double counting, an unknown price shown as zero, or stale limits shown
as if they were live.

## Approaches

1. **Read Codex's own logs (chosen).** Covers every use of Codex, and re-reading is safe. Cost: it
   depends on an undocumented file format and on importing logs before Codex compresses them.
2. **Have the round table script report its usage to Bridge.** Exact and simple, but misses every
   other Codex run and ties a separate skill to Bridge.
3. **Ask Codex for usage over `app-server`.** Best if it worked, but it returned no cost or tokens
   for this account. Used for the limits only.

## Design

**Import.** While Bridge runs with `codex` on PATH, it checks the log folder every 60 seconds and
re-reads only files whose size or time changed. One Codex turn becomes one ledger row, keyed by
session id and turn id, so re-reading updates the row. A turn still in progress is imported and
grows. Rows use the turn's own time and folder.

**Tokens.** Input excludes cached and cache-write tokens; output excludes reasoning, which is stored
as thinking. The columns therefore add up to Codex's own total.

**Price.** USD per 1M tokens, from OpenAI's pricing page on 2026-12-22, standard tier:

| Model | Input | Cached | Cache write | Output |
|---|---|---|---|---|
| gpt-6.3-astra | 8 | 0.40 | 10 | 40 |
| gpt-6.3-astra, over 272,000 | 16 | 0.80 | 20 | 60 |
| gpt-6-astra | 10 | 1 | 12.50 | 50 |
| gpt-6-astra, over 272,000 | 20 | 2 | 25 | 75 |

The long rate applies to a whole request whose input, cached included, is over 272,000 tokens, so
cost is worked out per request and then added up. Any other model is unknown cost. If one request in
a turn has no price, the whole turn is unknown.

**Limits.** Every 5 minutes, only while a Bridge window is connected, Bridge starts
`codex app-server`, reads the limits and closes it. If that fails it uses the newest limits in the
logs and the hover text says so, with their time. A window whose reset time has passed is shown as
`—`, because its new value is not known. Windows are named by their length, not their position.
Bridge keeps no account id or credit details.

**Usage tab.** The "Go usage" column becomes "Plan usage" because Codex and OpenCode Go rows now
share it. The subtitle mentions Codex only when there are Codex rows.

**Backfill.** `tools/backfill_codex.py` runs the same import under Python 3.14 for logs from the
start of the current month. It is safe to repeat, and is also the remedy if Bridge stays closed long
enough for logs to be compressed unread.

**Claude terminal gap.** In sessions Bridge has already recorded, the month scan counts only records
whose `entrypoint` is present and is not `sdk-py`.

**Rule change.** AGENTS.md gains a Codex line: logs read-only, `account/rateLimits/read` only, never a
model turn, never a write to Codex's folder, and no Codex in unit tests.

**Left to the builder:** internal helper names, and the Codex pill's exact colour within the themes.
