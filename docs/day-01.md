# Day 1: Foundation
Branch: `feature/day-01-foundation`

**Design:** an app factory lets tests inject settings. Routes, configuration, errors and middleware are separate. Database layers wait until they are needed.

## Windows PowerShell (from the project root)
```powershell
git init -b main
git switch -c feature/day-01-foundation
Copy-Item .env.example backend\.env
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/docs. On Linux/macOS use `python3.12 -m venv .venv`, `source .venv/bin/activate`, `cp ../.env.example .env`.

## Verify
```powershell
ruff check .
ruff format --check .
mypy app tests
pytest --cov=app
```
No migrations today.

## Acceptance
- Health returns 200 with `X-Request-ID`.
- Errors share one shape and hide internals.
- Wildcard CORS is rejected; all four checks pass.

## Git
Commit: `feat: initialize FastAPI foundation`

PR: Adds settings, JSON logging, request IDs, error handling, health endpoint, tests and the architecture plan.

## Interview questions
1. Why an app factory? Isolated configuration per test.
2. Why separate liveness and readiness? A database outage should stop traffic, not necessarily restart the process.
3. Why validate a client's request ID? It goes into logs and response headers.
4. Why not log exception messages? They may contain secrets; the cost is harder debugging.
