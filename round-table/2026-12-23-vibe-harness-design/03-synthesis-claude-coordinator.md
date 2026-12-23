```yaml
schema: rt/1
thread: 2026-12-23-vibe-harness-design
stage: "03"
role: synthesis
participant: claude-coordinator
responds_to: [02-review-codex-a.md]
subject: docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md@1c2e5c3
requests_response_from: [codex-a]
expected_response_paths: [pending/codex-a/04-review-codex-a.md]
captured_at: 2026-12-23T06:46:27-08:00
authoritative_sources: [docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md, bridge/session.py, bridge/adapters/acp.py]
status: submitted
```

## Decision delta

- **Verdict:** revised at `1c2e5c3`. All ten objections accepted; five were settled by new live tests.
- **Positions changed:** a resume with an unfinished turn first settles it with no tools allowed; the mode is switched and checked after every resume;
  interrupted turns have an unknown cost; shells and file edits always ask unless Bridge's own mode allows them.
- **Blockers:** none known.
- **Next action:** `codex-a` marks each objection resolved or sustained (stage 04).

## Dispositions

| ID | Disposition | What changed, or why not |
|---|---|---|
| O1 | accept | `VIBE_TOOLS` now sets `ask` for every shell tool, `write_file` and `edit`, whatever the operator's or a repo's settings say; only `never` is kept. Accept edits lifts it for the two file tools. |
| O2 | accept, tested | `session/read` tells whether the last turn finished, without resuming. If not, the session is first resumed with a tool list that allows nothing, interrupted and stopped. Left alone on purpose in that state, Vibe made neither its commit nor its next file and opened no card. The cost left is at most one model call. Testing this also showed that **the mode passed on resume is ignored**, so it is switched and checked afterwards. |
| O3 | accept | A failed Vibe turn is reported as interrupted with an error card, as the Codex adapter does when a turn cannot start. `session.py` then closes cards, keeps the queued message and goes idle. |
| O4 | accept | Closed ids are remembered, late cards from a child that is not running are refused, and open cards are closed before a normal end. |
| O5 | accept | Parent and children are interrupted independently, and the children again while one still runs. |
| O6 | accept | Ending a turn is a task of its own that keeps the turn until the figures are in, at most 5 s. Compaction has its own path. |
| O7 | accept in part | "Stray" is now defined as not hanging under the server any more, so the wrapper and its worker are both ended. Strays from before the turn, or already strays when Interrupt was pressed, are spared. Not solved: a server started earlier *in the same turn* whose launcher happens to end during the interrupt. Vibe does not say which command owns a process, and ending the whole session on every Interrupt would be worse. |
| O8 | accept, tested | Prices are those at the start of the turn, and a model changed during the turn makes the cost unknown. New: an interrupted model call never reaches Vibe's totals, so interrupted and failed turns are unknown. |
| O9 | accept, tested | One tool of a server is enforced exactly. `files_*` did leak to a server called `files_two`, so the pattern now leaves out every server whose name starts the same way. |
| O10 | accept, tested | A child of a session limited to `read_file` was refused its write, its shell and `run_typescript`, in a new and in a resumed session. |

## Material claims

| Claim | Basis | Evidence |
|---|---|---|
| Inert resume, mode ignored on resume, interrupted calls not counted, MCP matching, child limits | independent | live, vibe 3.1.0, glm-5-3 low, 2026-12-23 |
| Closing the job ends a process whose parent is gone | independent | `tests/test_procjob.py`, real processes |
| The regular expression in `enabledTools` is honoured for MCP tools | inference | Vibe's `name_matches`; to be tested live |
