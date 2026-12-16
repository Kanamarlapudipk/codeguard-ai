# Deployment and local launch

## Local development

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai
Copy-Item .env.example .env
docker compose up -d --wait
Set-Location backend
& ..\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

In another PowerShell window:

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai\frontend
npm ci
npm run dev
```

Open <http://localhost:3000>.

## Production-style containers

```powershell
Set-Location D:\Codeguard-ai\codeguard-ai
Copy-Item .env.example .env
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml ps
```

Run migrations before accepting traffic:

```powershell
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head
```

## GitHub credentials

Create a GitHub OAuth app and set:

- `GITHUB_OAUTH_CLIENT_ID`
- `GITHUB_OAUTH_CLIENT_SECRET`
- `GITHUB_OAUTH_REDIRECT_URI=http://localhost:3000/backend/api/v1/auth/github/callback`

For webhooks, set `GITHUB_WEBHOOK_SECRET` and configure the repository or GitHub App webhook endpoint to
`http://<host>/api/v1/webhooks/github`.

Never place credentials in tracked files or chat.

1. Create a GitHub OAuth application.
2. Set the callback URL to `http://localhost:3000/backend/api/v1/auth/github/callback`.
3. Put values only in the untracked root `.env`:

```dotenv
APP_ENV=local
JWT_SECRET=<generate-a-random-secret-at-least-32-characters>
GITHUB_OAUTH_CLIENT_ID=<OAuth app client id>
GITHUB_OAUTH_CLIENT_SECRET=<OAuth app client secret>
GITHUB_OAUTH_REDIRECT_URI=http://localhost:3000/backend/api/v1/auth/github/callback
GITHUB_WEBHOOK_SECRET=<random webhook secret>
```

Generate a JWT secret locally:

```powershell
[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(48))
```

The OAuth callback uses HttpOnly cookies; access and refresh tokens are not returned in the URL.

## AI provider

The default provider is the mock provider for tests. Ollama is supported with a local server:

```powershell
$env:LLM_PROVIDER="ollama"
$env:DEFAULT_MODEL="qwen2.5-coder:7b"
$env:EMBEDDING_MODEL="nomic-embed-text"
```

Ollama and external LLM services require network or local model setup. No live provider is invoked by tests.

Example Ollama `.env` configuration:

```dotenv
LLM_PROVIDER=ollama
LLM_BASE_URL=http://localhost:11434
DEFAULT_MODEL=qwen2.5-coder:7b
EMBEDDING_MODEL=nomic-embed-text
EMBEDDING_DIMENSIONS=384
```

OpenAI-compatible providers are not enabled by default. Do not put live API keys in tracked files.

## Rollback

```powershell
docker compose -f docker-compose.prod.yml down
docker compose -f docker-compose.prod.yml run --rm backend alembic downgrade 0001
```

This rollback preserves PostgreSQL and Redis volumes. Restore application images by pinning and rebuilding an earlier Git revision.
