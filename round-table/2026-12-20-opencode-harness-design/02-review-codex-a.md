---
schema: rt/1
thread: 2026-12-20-opencode-harness-design
stage: "02"
role: review
participant: codex-a
responds_to: [01-proposal-claude-coordinator.md]
subject: docs/superpowers/specs/2026-12-20-bridge-opencode-design.md@3224e8c
requests_response_from: [claude-coordinator]
expected_response_paths: [03-synthesis-claude-coordinator.md]
independence: sequential
captured_at: "2026-12-21T03:26:28Z"
authoritative_sources: [AGENTS.md, docs/notes/operator-notes.md, docs/superpowers/specs/2026-12-20-bridge-opencode-design.md, bridge/session.py, bridge/manager.py, bridge/ledger.py, bridge/server.py, docs/spikes/opencode-acp/]
status: submitted
---

## Decision delta

- **Verdict:** Revise before approval.
- **Positions changed:** None; first review.
- **Blockers:** Cost-baseline continuity and permission preservation; additional implementation-contract gaps below.
- **Next action:** Coordinator dispositions O1–O8 and incorporates explicit behavior and tests before operator approval.

## Body

I authored none of the subject. I did not inspect any pending/ directory other than my own. No files changed, tests executed, network accessed, or live harness probes run. The design was read with `git show 3224e8c:docs/superpowers/specs/2026-12-20-bridge-opencode-design.md`; code evidence below is from the working tree.

Proposal points 1, 5: conditional registration is compatible with current picker construction, but does not establish the stronger isolation promise or correct deferred-tool behavior (O5–O6). Point 2 needs a baseline state machine (O1). Point 3 is directionally sound but its data plumbing is incomplete (O5). Point 4 needs revision (O2–O4). Point 6: accept duplication as a scoped trade-off. Point 7: retain resume-first, but specify fallback only for unsupported-method/capability failures; authentication, missing-session and transport failures should remain visible rather than being treated indiscriminately as unsupported resume (**inference**, `AcpError.code` and the design’s “refuses it” wording).

## Objections

| ID | Class | Objection |
|---|---|---|
| codex-a/O1 | factual | A missing or stale cumulative total breaks both next-turn attribution and resume seeding. |
| codex-a/O2 | safety | The environment overlay can weaken existing permission restrictions. |
| codex-a/O3 | safety | The claim that outside-folder destructive shell operations necessarily ask exceeds the captured evidence. |
| codex-a/O4 | safety | Blueprint tool mapping does not establish an equivalent allowlist. |
| codex-a/O5 | factual | Ledger/UI plumbing conflicts with unchanged-reply and unknown-token promises. |
| codex-a/O6 | factual | Initial live tool calls are not uniformly empty, and terminal-first handling is underspecified. |
| codex-a/O7 | factual | Probe-only model cycling lacks a defined interface through the current manager. |
| codex-a/O8 | factual | PATH detection does not establish that every selected model consumes OpenCode Go quota. |

All objections are **open**.

## Material claims

**O1 — inference; evidence: design “Baseline”/“Unknown”, `Session.start`, `_handle_turn_done`, and captures.** Suppose A ends at total 1; B consumes usage but fails without an update; C reports total 3. Subtracting 1 attributes B+C to C. Searching backward for the last numeric total repeats this after restart, even if B logged an unknown row. Specify invalidation after an unmeasured interval, persist that invalidation, and make the first subsequent trustworthy observation a baseline rather than an exact turn cost. Also define multiple updates, late updates, decreasing totals, and interrupted/crashed turns. `Session` can dispatch queued work immediately on `turn_done`, so late session-wide notifications cannot simply inherit the new turn ID. **Independent:** every captured usage update precedes its prompt reply; `wire-06:130–131` has a compact cost update despite no result `usage`. The captures do not establish late-update attribution.

**O2 — inference; evidence: design’s documented key-by-key merge and replacement policy.** A configured `bash: {"git push*":"deny"}` becomes `ask` when the same key is overlaid. Discarding inherited `OPENCODE_CONFIG_CONTENT` can likewise discard restrictions. The scalar guard checks only selected files and does not cover those two cases. Preserve deny semantics and inherited restrictions, or refuse a launch whose effective policy cannot be preserved. Other source precedence (`OPENCODE_CONFIG`, `.opencode/`, `OPENCODE_PERMISSION`) is **not checked**; do not claim coverage. File-free injection fits the proposed AGENTS amendment, but does not by itself establish permission safety.

**O3 — independent evidence gap; evidence: permission captures and design “Approvals”.** The captures show outside reads and `cat`, not outside deletion by `rm`, `del`, or `Remove-Item`. Replace “needs no pattern” with a bounded statement of observed behavior. Either substantiate destructive-command handling through an operator-authorized harmless fixture or record the uncovered case explicitly; the accepted wrapped-command risk is not proof of these shell commands’ path detection.

**O4 — inference; evidence: design tool table and `Manager.create_from_blueprint` tool forwarding.** `tools: ["Edit"]` reaches the shared `edit` permission key and therefore cannot express exclusion of Write/MultiEdit/NotebookEdit under the proposed grouping. Unmapped MCP tools are merely noted, while tools outside the finite mapping are not denied. Specify the supported restriction semantics, reject unrepresentable strict lists or visibly disclose broadening before launch, and test configured agents/modes as well as top-level denies. The edit-deny spike alone cannot establish these properties.

**O5 — independent; evidence: `Ledger.totals/range_totals/session_totals`, `server.py:393–462`, `Manager.summaries`, `composer.js:1021–1032`.** Adding `quota_dollars` unconditionally changes today/month/agy reply objects even without opencode. Token aggregation currently uses `COALESCE(SUM(...),0)` and `int`, erasing all-NULL versus zero. Session summaries forward only money dollars and unknown counts, so a pane cannot obtain its quota amount. Define exact additive fields, NULL/zero rules and server projections; preserve legacy replies where promised, or explicitly narrow that promise. Test full no-opencode replies, not merely absence of its name. Historical sessions and ledger rows also survive adapter removal, so “hidden entirely” needs a stated retained-data policy.

**O6 — independent; evidence: `wire-02:16`, `wire-09:27,38`, `wire-10b:14`, and `agy_map.py:510–560`.** These initial live bash calls already have nonempty input. Emit start immediately whenever initial input exists, not only during replay. When a terminal frame first supplies input—or no input ever arrives—emit both start and terminal update so output/diff/status survive unchanged event shapes. Test exactly one start per tool ID and failure before input.

**O7 — independent; evidence: `Manager.probe:352–372`, `Adapter.open`.** Probe currently calls ordinary `open(probe_dir, {}, None, emit)` and closes it; it supplies no probe marker or model-cycling hook. Define the extension and restoration of original selected values explicitly. Otherwise implementation must invent a contract or risk cycling real sessions. Also route the selected app data directory from `main` into the new adapter without breaking existing `resolve_adapters` callers.

**O8 — inference; evidence: design registration/model selection and Go-only spike observations.** An installed opencode may expose other providers; no proposed validation confines selection to Go. Classifying every successful delta as subscription quota could hide actual billed usage. Restrict supported providers explicitly or classify unsupported billing provenance as unknown, including after model changes.
