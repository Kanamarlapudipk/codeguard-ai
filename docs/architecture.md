# Architecture

## System

```mermaid
flowchart LR
  Browser[Developer Browser] --> Frontend[Next.js]
  Frontend -->|Rewrite| API[FastAPI]
  GitHub[GitHub OAuth/API/Webhooks] --> API
  API --> Redis[(Redis)]
  Redis --> Worker[Review Worker]
  Worker --> Agents[Security/Bug/Quality/Performance/Test/Docs]
  Agents --> Supervisor[Supervisor]
  Supervisor --> PostgreSQL[(PostgreSQL + pgvector)]
  Supervisor --> GitHub
  PostgreSQL --> Frontend
```

## Components

- Next.js provides the SaaS dashboard and proxies browser API traffic through `/backend`.
- FastAPI provides authentication, GitHub integrations, review APIs and webhook handling.
- Redis handles review queue jobs and temporary replay/progress state.
- PostgreSQL is the durable source for users, repositories, pull requests, reviews, findings and agent executions.
- pgvector stores repository code embeddings.
- The worker executes deterministic agents and optional configured LLM providers.
- The supervisor deduplicates findings and calculates the quality score.

## Database

```mermaid
erDiagram
  users ||--o{ repositories : owns
  users ||--o{ refresh_tokens : has
  users ||--o{ reviews : authors
  repositories ||--o{ pull_requests : contains
  repositories ||--o{ reviews : relates
  repositories ||--o{ code_embeddings : indexes
  pull_requests ||--o{ reviews : triggers
  reviews ||--o{ review_findings : produces
  reviews ||--o{ agent_executions : runs
```

## Security boundaries

- OAuth access and refresh tokens are not exposed in callback URLs.
- GitHub credentials are encrypted at rest.
- Repository content is marked untrusted.
- Protected review data is scoped to the database review author.
- Workers never execute repository code.
