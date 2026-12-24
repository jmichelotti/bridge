"""What a chat still waits for after its turn (ON-039)."""
from __future__ import annotations

import pytest

from bridge.background import made_to_stay, waits_for

NOW = 10_000.0


def _task(what: str = "command", command: str = "pytest -q", age: float = 5.0, background: bool = True) -> dict:
    return {"task_id": "t", "tool_id": "x", "what": what, "description": "d", "background": background, "command": command, "ts": NOW - age}


REVIEW = "python ~/.claude/skills/round-table/rt-codex.py --thread 2026-12-23-x --stage 02 --role review --task-file t.md"


@pytest.mark.parametrize(
    ("tasks", "what"),
    [
        ([], ""),
        ([_task()], "a command"),
        ([_task(), _task()], "2 commands"),
        ([_task("agent", "")], "a subagent"),
        ([_task("agent", ""), _task("agent", "")], "2 subagents"),
        ([_task(command=REVIEW)], "the reviewer"),
        ([_task(command=REVIEW), _task(command=REVIEW)], "2 reviewers"),
        ([_task(), _task("agent", "")], "2 tasks"),
        ([_task(background=False)], ""),  # its step is still open, so the turn is too
        ([_task(age=3601)], ""),  # whatever it is, nobody waits for it any more
        ([_task(command="python -m http.server 8765 --bind 127.0.0.1")], ""),
        ([_task(command="npm run dev")], ""),
        ([_task(command="npx vite --port 3000")], ""),
        ([_task(command="uvicorn app:app --reload")], ""),
        ([_task(command="tail -f build.log")], ""),
        ([_task(command="npm run dev"), _task()], "a command"),
        ([_task(command="python scripts/reserve_ids.py")], "a command"),
        ([_task(command="python tests/test_server.py")], "a command"),
        ([_task(command="cat rt-codex.py")], "a command"),
    ],
)
def test_waits_for(tasks, what):
    assert waits_for(tasks, NOW) == what


@pytest.mark.parametrize(
    "command",
    [
        "npx vite build", "vite build --mode production", "gh pr checks 41 --watch", "gh run watch 123 --exit-status", "ng test --watch=false", "npx jest --watch=false",
        "npx vitest run --watch=false", "npm install vite", "npm i -D nodemon", "pip install uvicorn", "pytest tests/serve", "uv add gunicorn uvicorn", "uv run --with uvicorn python check.py",
        "git clone https://github.com/vitejs/vite", "tail -f build.log | grep -m1 done", "npm run watch:once", "yarn dev:build", "npm run build", "npm test", "make", "make build",
        "timeout 20 npm run dev", "npm run dev & sleep 4 && curl -s localhost:3000 && kill $!", "docker compose up -d", "docker compose up --wait && pytest", "docker build -f Dockerfile .",
        "kubectl apply -f app.yaml", "grep -rw server src", "python scripts/reserve_ids.py", "python tests/test_server.py", "python app.py", "echo npm run dev", "cat server.js 2>&1", "", "&&", "a=b",
    ],
)  # fmt: skip
def test_work_that_ends_is_waited_for(command):
    """Said to be done while it runs is the worse mistake of the two: Bridge would be wrong about something still at work."""
    assert made_to_stay(command) is False


@pytest.mark.parametrize(
    "command",
    [
        "node server.js", "node ./src/server.mjs --port 1", "python3 dev_server.py", "flask run", "flask --app web run", "hugo server", "rails server", "next dev", "npx next dev", "npx --yes next dev -p 3001",
        "ng serve", "docker compose up", "docker-compose -f dev.yml up", "php -S localhost:8000", "php artisan serve", "cargo watch -x run", "tsc -w", "tsc --watch", "jupyter lab", "npm --prefix web run dev",
        "pnpm --filter web dev", "deno task dev", "npx http-server", "streamlit run app.py", "Get-Content build.log -Wait", "tail -F log", "tail -n 50 -f a.log", "python -m uvicorn app:app", "uv run uvicorn app:app",
        "npm run dev:web", "dotnet watch", "make serve", "npm run build && npx serve dist", "cd web && npm run dev", "PORT=3000 npm start", "cross-env NODE_ENV=dev nodemon index.js", "npm run dev > dev.log 2>&1",
        "bash -c 'npm run dev'", "cmd /c npm run dev", "./node_modules/.bin/vite", ".venv/Scripts/uvicorn.exe app:app", "vite --port 3000", "python manage.py runserver", "kubectl logs -f pod", "yarn start | tee out.txt",
        "python -m http.server 8765 --bind 127.0.0.1", "jest --watch",
    ],
)  # fmt: skip
def test_servers_and_watchers_are_not_waited_for(command):
    assert made_to_stay(command) is True


def test_a_huge_command_is_looked_at_quickly():
    import time

    began = time.perf_counter()
    for text in ("x " * 100_000, "npm run " * 50_000, "a=b " * 50_000, "&" * 200_000):
        made_to_stay(text)
    assert time.perf_counter() - began < 1.0
