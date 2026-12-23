# Testing

## Backend

The backend uses Pytest, Pytest-Cov, Ruff and strict Mypy.

Integration tests use live PostgreSQL and Redis when `RUN_INTEGRATION=1`.

```powershell
$env:RUN_INTEGRATION="1"
python -m pytest -v --cov=app --cov-report=term-missing
python -m ruff check .
python -m ruff format --check .
python -m mypy app tests
```

## Frontend

The frontend uses ESLint, TypeScript, Vitest and Playwright.

```powershell
npm run lint
npm run typecheck
npm run test
npm run test:e2e
npm run build
npm audit
```

Playwright verifies the landing page, login, protected dashboard state, navigation, proxy health and proxy readiness.
