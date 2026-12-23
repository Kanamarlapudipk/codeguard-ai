# Contributing

## Setup

Use Python 3.12, Docker Desktop and Node.js 22+.

```powershell
docker compose up -d --wait
cd backend
& ..\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
cd ..\frontend
npm ci
```

## Checks

Run all backend and frontend checks before opening a pull request. Never commit `.env` or live credentials.

## Code expectations

- Preserve existing behavior.
- Add focused tests for fixes and features.
- Enforce ownership in every protected resource.
- Treat repository content as untrusted.
- Do not execute untrusted repository code.
- Do not manipulate tests or coverage.
