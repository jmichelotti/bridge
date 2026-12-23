---
schema: rt/1
thread: 2026-12-22-codex-harness-design
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md@74c2799
requests_response_from: []
independence: sequential
captured_at: 2026-12-22T21:05:52-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md, bridge/session.py, bridge/manager.py, bridge/server.py, bridge/codex_usage.py, bridge/codex_tracker.py, bridge/adapters/acp.py, bridge/adapters/opencode.py]
status: submitted
---

## Decision delta

- **Verdict:** Revise before enabling live sessions. The approval guarantee and several lifecycle transitions are unsupported.
- **Positions changed:** None. First review.
- **Blockers:** O1–O9. O10–O12 require accounting and isolation coverage before release.
- **Next action:** Coordinator should amend the design and make the failure sequences below acceptance tests. Omit capabilities whose enforcement remains unverified.

## Body

I did not inspect any pending/ directory other than my own. I authored none of the subject. I independently inspected the named working-tree sources. I accept the recorded probes as observations only. I did not run Codex or inspect its schema, configuration or logs.

1. **Cards.** The observed commit request establishes one blocked operation. It cannot establish universal mediation under inherited rules, additional writable roots, MCP tools or child policies. A settings notification confirms a reported configuration. The design's own readiness experiment distinguishes that from enforcement. See O1–O4.
2. **Trust.** Retain the observed start/update approach provisionally. Resume, trusted folders and persistent permission responses need separate coverage. I found no independently established additional config write. See O5.
3. **States.** The existing message-card, RPC consumer and autonomous-turn paths need explicit integration changes. See O6–O9.
4. **Usage.** Accept importer ownership subject to O10–O11. A row-count assertion alone misses inflated token totals.
5. **Blueprints.** A read-only shell with individually approved escalation can describe a restricted editing mode. It cannot establish the advertised tool allowlist. See O4.
6. **Work PC.** A fresh installation can remain unchanged. Recovered data and the shared permission renderer defeat the blanket promise unless handled explicitly. See O12.

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O1 | safety | Inherited allow rules and tools can defeat the unconditional card promise. Require `app_rules=False`, verify effective writable roots, temporary-directory exceptions, network and reviewer, and demonstrate enforcement with pre-existing allow rules and external tools. Refuse unsupported configurations or explicitly obtain operator agreement to narrower guarantees. |
| codex-a/O2 | safety | A timed-out update may already have enabled Auto-review while the UI retains Ask. Serialize changes while idle, correlate the target thread and full expected settings, and block sends until both reply and confirmation arrive. On ambiguity close the session or verify restoration before reuse. |
| codex-a/O3 | safety | Omitting sandbox on start/resume does not force read-only. Resume also omits reviewer and approval policy. Require safe initial settings where supported, reject unexpected pre-confirmation activity, and disable autonomous work and subagents until their initial and inherited enforcement is established. A notification after execution cannot prevent it. |
| codex-a/O4 | safety | A turn-scoped permissions grant can enable subsequent writes despite declining file-change cards. Deny write grants for restricted sessions. Refuse unrepresentable lists, including omitted capabilities still callable through image viewing, skills or apps. Prevent empty or broader `tools` overrides from erasing blueprint restrictions. |
| codex-a/O5 | safety | A clean config hash on one path does not cover resume or rules persistence. Test start, resume, mode changes and every approval response against disposable trusted and untrusted homes, comparing config and rules. Construct responses from an explicit nonpersistent allowlist and reject unknown variants. |
| codex-a/O6 | factual | `Session.answer` consumes a message card without forwarding or sending anything and can leave `waiting` with no request. Implement a validated message-answer path for plans and async questions. Confirm the mode switch before consuming approval, preserve the card on failure, and dispatch exactly once. |
| codex-a/O7 | factual | Completion can synchronously dispatch queued work inside the sole RPC consumer. Awaiting `turn/start` there deadlocks its reply. Use `_send_call` plus a separate watcher, release old turn state before emitting completion, and bound interrupt waits including start failure, compact and review. |
| codex-a/O8 | factual | A queued `serverRequest/resolved` can run before the spawned request task registers its card. Register synchronously or retain withdrawal tombstones, suppress late replies, and settle all pending futures on termination. Test consecutive request/withdrawal frames without yielding. |
| codex-a/O9 | factual | `Session` accepts autonomous working only from idle. A start during message waiting is ignored and its completion cannot match. Track both Bridge and Codex turn IDs, reconcile message cards before autonomous work, and reject overlapping or stale completions. Keep child requests from surviving parent completion unnoticed. |
| codex-a/O10 | factual | Existing usage recording, pane lookup and refresh paths are incompatible with importer-only accounting. Skip `ledger.record` for Codex, query quota by `harness_session_id`, and push updated session summaries after import. Wake one serialized scan loop, retain periodic scanning and retry delayed log flushes. |
| codex-a/O11 | factual | The parser assigns all subsequent contexts to the first session ID. If child logs replay parent token records, those become distinct child rows. Verify a real scrubbed parent/child pair and resumed history against per-request totals, excluding inherited usage if present. |
| codex-a/O12 | factual | Recovery retains unavailable harness sessions and summaries expose them. Shared reason rendering also changes other harnesses. Gate Codex visibility on availability, preserve stored history, scope the renderer change or acknowledge it, and test absent CLI with saved sessions and defaults. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| O1–O3 enforcement remains unproven | accepted | Design, What was observed and Risks. The unconfigured sandbox echoed write settings. Child inheritance was explicitly unchecked in the proposal. |
| O1–O3 failure scenarios | inference | A lost confirmation does not undo an applied update. Inherited authorization can precede a client request. `session.py` `_handle_request_opened` permits app-rule auto-answer. |
| O4–O5 restrictions and persistence | inference | Design, Requests and Blueprints. `manager.py` blueprint merge skips tools when override key exists. Actual resume writes and grant behavior are not checked. |
| O6–O9 state and scheduling | independent | `session.py` `answer`, `_on_adapter_event`, `_handle_turn_done`, `send_queued`. `acp.py` `_consumer_loop` awaits notifications and schedules requests. `opencode.py` `send` demonstrates separate reply watching. |
| O10 accounting paths | independent | `server.py` `on_turn`, `_watch_codex`. `manager.py` `summaries`. `codex_tracker.py` `import_logs`. `codex_usage.py` `parse_log`, `scan`. |
| O11 actual inherited token records | not checked | `parse_log` explicitly anticipates repeated parent metadata. That alone does not prove token replay. |
| O12 recovery and visibility | independent | `manager.py` `recover_after_restart`, `summaries`. `server.py` harnesses response returns saved defaults. |
