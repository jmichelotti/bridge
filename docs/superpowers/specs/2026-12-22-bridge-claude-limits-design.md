# Claude usage limits in the statusline: design (ON-034)

**Status:** approved by the operator in chat, 2026-12-22, with one change: show percent used, for
Claude and for Codex.

## Why

The statusline shows Claude's month in dollars, which on a subscription does not say how close the
5-hour and 7-day limits are.

## What was observed (Claude Code 2.1.356, claude-agent-sdk 0.2.193, 2026-12-22)

- A `get_usage` control request, sent on an SDK connection with no prompt and no settings sources,
  answers in about 1 second (connecting took 0.3 s). It runs no model turn and leaves no transcript.
- The reply has `rate_limits_available` and `rate_limits.five_hour` / `rate_limits.seven_day`, each
  with `utilization` (percent used, 0-100) and `resets_at` (ISO time).
- The SDK has no public method for this request, so Bridge uses `_query._send_control_request`.
- `rate_limit_event` messages in recorded turns carry no percentages for these windows.

## Goals

- `claude: 5h 34% used · 7d 43% used · $412.10` and `codex: 5h 11% used · 7d 15% used · ~$38.30`.
- Amber at 70% used or more, red at 90% or more. For Claude, a stronger colour from the spend cap or
  an unknown cost wins. Reset times on hover. The dollar figure and cap are unchanged.
- Looked up every 5 minutes while a window is open, whether or not a Claude session is running.
- A failed lookup keeps the last reading, marked with its time on hover. A window that has reset since
  the reading shows `—`. With no reading, or an account without plan limits, only the dollars show.

**Not goals:** the separate weekly limit for one model (Fable); limits in the Usage tab; warnings.

**Would make it a failure:** a stale figure shown as live, an unknown figure shown as 0%, a lookup
that costs a model turn, runs the operator's hooks, or delays the statusline.

## Approaches

1. **A short-lived SDK connection for each lookup (chosen).** Always current, and stays inside the
   rule that Claude is driven only through the SDK. Cost: an undocumented request, and one brief
   Claude process every 5 minutes.
2. **Ask through sessions already open.** No extra process, but goes stale when none is open.
3. **Call Anthropic's usage address directly.** Bridge would have to handle the login token.

## Design

`bridge/claude_limits.py` does the lookup and keeps the last reading in the same shape as the Codex
limits. The connection uses no settings sources, no tools and no MCP servers. An API key or an outer
Claude session's variables are blanked for that process only, never in Bridge's own environment. The limits shape changes from `left_percent` to
`used_percent` everywhere. If a Claude update removes the request, the lookup fails, the log gets one
warning, and the statusline falls back as above.
