# Day 2: Database and infrastructure
Branch: `feature/day-02-infrastructure`. Start Docker Desktop first.

## Files
| File (under `backend/` unless noted) | Purpose |
|---|---|
| `docker-compose.yml` (root) | PostgreSQL and Redis with volumes and health checks |
| `app/db/session.py` | Engine and per-request session |
| `app/db/base.py` | ORM base for later models |
| `app/core/resources.py` | Opens and closes shared clients |
| `app/api/v1/ready.py` | Readiness probes |
| `alembic.ini`, `alembic/env.py`, `script.py.mako` | Migration setup, no stored credentials |
| `alembic/versions/0001_enable_pgvector.py` | First migration |
| `tests/test_readiness.py` | Tests without infrastructure |
| `tests/test_integration.py` | Tests against real services |

## Windows PowerShell
From the project root. Edit `.env` and replace both passwords before starting.
```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
docker compose up -d --wait
docker compose ps
cd backend
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
alembic current
ruff check .
ruff format --check .
mypy app tests
$env:RUN_INTEGRATION="1"
pytest --cov=app
uvicorn app.main:app --reload
```
In a second window:
```powershell
curl.exe -i http://127.0.0.1:8000/api/v1/ready
docker compose stop redis
curl.exe -i http://127.0.0.1:8000/api/v1/ready
curl.exe -i http://127.0.0.1:8000/api/v1/health
docker compose start redis
```

## Notes
- The root `.env` serves Compose and the app. A leftover `backend\.env` overrides it when you run from `backend`.
- Port already in use: change `POSTGRES_PORT` or `REDIS_PORT` in `.env`.
- The PostgreSQL password is set when the volume is first created. Editing `.env` later does not change it.
- `docker compose down` keeps data; adding `-v` deletes it.

## Acceptance
- Both containers are healthy and `alembic current` shows `0001 (head)`.
- All checks and tests pass with no skips.
- `/ready`: 200, then 503 with Redis stopped, while `/health` stays 200.

## Commit and PR
`feat: add PostgreSQL, Redis, migrations and readiness check`

PR: Adds Compose services, async database and Redis resources, pgvector migration, `/ready`, safe 503 handling and tests.

## Interview questions
1. Why does `/health` ignore the database? Restarting the API cannot repair it.
2. Why one engine but many sessions? The engine pools connections; a session holds one unit of work and is not safe to share between tasks.
3. Why `expire_on_commit=False`? It avoids implicit reloads, which fail in async code.
