# CodeGuard AI

AI-assisted code review platform, in development (Day 2 of 30).

Implemented: FastAPI foundation, PostgreSQL with pgvector, Redis, migrations, `/api/v1/health` and `/api/v1/ready`.

- [Setup](docs/day-01.md)
- [Architecture and roadmap](docs/architecture.md)

## Infrastructure (Day 2)

PostgreSQL with pgvector and Redis run in Docker Compose. `/api/v1/health` is liveness; `/api/v1/ready` returns 503 if either service is unreachable. Setup: [docs/day-02.md](docs/day-02.md).
