"""Fill existing Bridge turns from OpenCode Go history (ON-059). Never import unrelated chats."""
from __future__ import annotations

import math
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from typing import NamedTuple

from bridge.ledger import Ledger
from bridge.opencode_limits import history_connection

# Read only accounting fields. A user message inserted for automatic compaction
# or synthetic continuation belongs to the preceding operator turn.
_STEPS = """
SELECT u.id,
    EXISTS (SELECT 1 FROM part WHERE message_id=u.id AND
        (data->>'$.synthetic'=1 OR (data->>'$.type'='compaction' AND data->>'$.auto'=1))),
    a.data->>'$.time.completed', a.data->>'$.providerID' || '/' || (a.data->>'$.modelID'),
    a.data->>'$.tokens.input', a.data->>'$.tokens.output', a.data->>'$.tokens.reasoning',
    a.data->>'$.tokens.cache.read', a.data->>'$.tokens.cache.write', a.data->>'$.cost',
    a.data->>'$.finish', EXISTS (SELECT 1 FROM part WHERE message_id=a.id AND data->>'$.tool'='task')
FROM message a JOIN message u ON u.id=(a.data->>'$.parentID') AND u.session_id=a.session_id
WHERE a.session_id=? AND a.data->>'$.role'='assistant' AND u.data->>'$.role'='user'
ORDER BY u.time_created, u.id, a.time_created, a.id
"""


class _Step(NamedTuple):
    completed: int | None
    model: str
    tokens: tuple[int, ...]
    cost: float | None
    finish: str
    task: bool


def _groups(db: sqlite3.Connection, session: str) -> list[list[_Step]]:
    groups = []
    previous = None
    for parent, automatic, end, model, *tokens, cost, finish, task in db.execute(_STEPS, (session,)):
        if parent != previous and not automatic:
            groups.append([])
        if groups:
            groups[-1].append(_Step(end, model, tuple(tokens), cost, finish, task))
        previous = parent
    return groups


def reconcile(ledger: Ledger, path: Path) -> int:
    if not path.is_file():
        return 0
    sessions = defaultdict(list)
    for key, session, ts, model in ledger.missing_opencode_usage():
        sessions[session].append((key, ts, model))
    if not sessions:
        return 0

    updates = []
    with closing(history_connection(path, path.with_name(path.name + "-wal").exists())) as db:
        for session, turns in sessions.items():
            groups = _groups(db, session)
            # Match on receipt time before filtering incomplete or unpriced
            # groups, so even a failed turn can make a match ambiguous.
            candidates = defaultdict(list)
            for group in groups:
                end = group[-1].completed
                if isinstance(end, int):
                    for key, ts, model in turns:
                        if 0 <= ts * 1000 - end <= 2000:
                            candidates[key].append(group)
            uses = Counter(group[-1].completed for matches in candidates.values() for group in matches)
            for key, _, model in turns:
                if len(candidates[key]) != 1:
                    continue
                group = candidates[key][0]
                if uses[group[-1].completed] != 1 or group[-1].finish != "stop":
                    continue
                # Subagent costs live in separate sessions. Never count a partial total.
                if any(s.model != model or s.task or s.completed is None for s in group):
                    continue
                if any(type(v) is not int or v < 0 for s in group for v in s.tokens):
                    continue
                tokens = [sum(values) for values in zip(*(s.tokens for s in group))]
                costs = [s.cost for s in group]
                cost = None
                if all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in costs):
                    cost = sum(costs)
                updates.append((*tokens, cost, cost, key))
    return ledger.fill_opencode_usage(updates) if updates else 0
