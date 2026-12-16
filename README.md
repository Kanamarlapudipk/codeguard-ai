# CodeGuard AI

CodeGuard AI is an autonomous pull request review platform with a FastAPI backend, PostgreSQL/pgvector persistence, Redis job state and a Next.js developer dashboard.

It supports GitHub OAuth, repository and pull request discovery, structured multi-agent analysis, finding aggregation, review history, SSE progress updates and human-approved GitHub publishing.

## Features

- GitHub OAuth with HttpOnly session cookies
- Repository and pull request discovery
- Unified diff ingestion and code chunking
- Mock and Ollama LLM providers
- pgvector embeddings and repository-scoped RAG context
- Security, bug, quality, performance, test and documentation agents
- Finding deduplication and transparent quality scoring
- Durable review, finding and agent-execution history
- Redis-backed review queue and temporary runtime state
- Next.js dashboard, analytics, findings, diff and progress views
- HMAC GitHub webhook verification and replay protection
- Docker Compose development and production configurations

## Architecture

```mermaid
flowchart LR
  Browser[Developer Browser] --> Frontend[Next.js Dashboard]
  Frontend -->|Rewrite| API[FastAPI]
  GitHub[GitHub OAuth/API/Webhooks] --> API
  API --> Redis[(Redis Queue)]
  Redis --> Worker[Review Worker]
  Worker --> Agents[Six Specialized Agents]
  Agents --> Supervisor[Supervisor]
  Supervisor --> PostgreSQL[(PostgreSQL + pgvector)]
  Supervisor --> GitHub
```

PostgreSQL is the durable source for users, repositories, pull requests, reviews, findings and agent executions. Redis provides queues, replay dedupe and short-lived review progress.

## Local launch

Requirements: Windows, Python 3.12, Docker Desktop, Node.js 22+.

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai
Copy-Item .env.example .env
docker compose up -d --wait

cd backend
& ..\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

In another terminal:

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai\frontend
npm ci
npm run dev
```

Open:

- Frontend: `http://localhost:3000`
- API docs: `http://localhost:8000/docs`
- Health: `http://localhost:3000/backend/api/v1/health`
- Readiness: `http://localhost:3000/backend/api/v1/ready`

## Production Docker

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai
docker compose -f docker-compose.prod.yml up -d --build --wait
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head
```

Open `http://127.0.0.1:3000`.

## Configuration

Copy `.env.example` to `.env`. Never commit `.env` or live secrets.

Required for production:

- `JWT_SECRET`: at least 32 random characters
- `POSTGRES_PASSWORD`
- `REDIS_PASSWORD`

GitHub:

- `GITHUB_OAUTH_CLIENT_ID`
- `GITHUB_OAUTH_CLIENT_SECRET`
- `GITHUB_OAUTH_REDIRECT_URI`
- `GITHUB_WEBHOOK_SECRET`

LLM:

- `LLM_PROVIDER=mock` or `ollama`
- `LLM_BASE_URL`
- `DEFAULT_MODEL`
- `EMBEDDING_MODEL`
- `EMBEDDING_DIMENSIONS`

## Testing

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai\backend
$env:RUN_INTEGRATION="1"
python -m pytest -v --cov=app --cov-report=term-missing
python -m ruff check .
python -m ruff format --check .
python -m mypy app tests
```

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai\frontend
npm run lint
npm run typecheck
npm run test
npm run test:e2e
npm run build
npm audit
```

## Documentation

- [Deployment](docs/deployment.md)
- [Architecture](docs/architecture.md)
- [Security audit](docs/security-audit.md)
- [Development progress](docs/development-progress.md)

## Screenshots

Verified Playwright captures:

- [Landing page](docs/screenshots/landing.png)
- [GitHub sign-in](docs/screenshots/login.png)
- [Unauthenticated dashboard state](docs/screenshots/overview-empty.png)

Live GitHub and external LLM behavior requires credentials. Mock and deterministic agent evaluations do not claim real-provider accuracy.
