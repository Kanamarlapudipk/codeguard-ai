# CodeGuard AI: plan and architecture

## Scope
Review GitHub pull requests and pasted code with static tools and LLM agents. It assists human review and does not prove code is secure.

## Functional requirements
- FR1 Accounts, roles, organizations, GitHub OAuth.
- FR2 GitHub App: sync, webhooks, comments, check runs.
- FR3 Review jobs with validated, stored findings.
- FR4 Dashboard, playground, fix proposals, analytics.

## Non-functional targets (not yet measured)
- Webhook acknowledged in under 2 s; work runs in Celery.
- Tenant isolation on every query; secrets redacted before storage or LLM calls.
- No host execution of repository code; explicit consent for external AI.
- Retry-safe jobs, partial results, 80% backend coverage.

## MVP and advanced
| MVP | Advanced |
|---|---|
| Auth, GitHub App, webhooks | Organizations and team administration |
| Ruff, Bandit, Semgrep, Gitleaks | RAG, pgvector, incremental indexing |
| Bug, security, validation, summary agents | Performance, quality, test, dependency agents |
| Findings UI, playground, PR comments | Fix branches, analytics, notifications |

## Technology rationale
| Choice | Reason |
|---|---|
| FastAPI, Pydantic | Async, typed contracts, OpenAPI |
| PostgreSQL, pgvector | Relations and vectors in one store |
| Celery, Redis | Durable background work outside requests |
| LangGraph | Explicit parallel graph with partial failure |
| Next.js, Monaco | Typed UI with a real diff editor |

## System
```mermaid
flowchart LR
  U[Browser: Next.js] --> A[FastAPI]
  G[GitHub] -->|signed webhook| A
  A --> P[(PostgreSQL + pgvector)]
  A --> R[(Redis)]
  R --> W[Celery worker]
  W --> P
  W --> T[Static tools]
  W --> L[LLM providers]
  W --> G
```

## Agent workflow
```mermaid
flowchart TD
  Q[Webhook or manual] --> V[Validate and create job] --> F[Fetch diff and context]
  F --> S[Static tools and secret redaction] --> O[Orchestrator]
  O --> B[Bug] & C[Security] & D[Performance] & E[Quality] & H[Tests] & I[Dependencies]
  B & C & D & E & H & I --> X[Validate and deduplicate] --> Y[Summary] --> Z[Save] --> K[Publish if authorized]
```

## Database
All tables get a UUID `id`, `created_at`, `updated_at`; tenant data carries `organization_id`.
```mermaid
erDiagram
  users ||--o{ organization_members : joins
  organizations ||--o{ organization_members : has
  users ||--o{ refresh_tokens : owns
  users ||--o{ notifications : receives
  organizations ||--o{ github_installations : has
  organizations ||--o{ audit_logs : records
  organizations ||--o{ review_policies : defines
  github_installations ||--o{ repositories : grants
  github_installations ||--o{ webhook_events : receives
  repositories ||--|| repository_settings : configures
  repositories ||--o{ pull_requests : has
  repositories ||--o{ commits : has
  repositories ||--o{ code_embeddings : indexes
  repositories ||--o{ reviews : has
  pull_requests |o--o{ reviews : triggers
  reviews ||--o{ review_findings : produces
  reviews ||--o{ agent_executions : runs
  agent_executions ||--o{ llm_usage : consumes
  review_findings ||--o{ review_feedback : gets
```
Playground reviews need a nullable repository on `reviews`; settle this in the migration that creates that table.

## 30 days
1 foundation; 2 database, Redis, Docker Compose; 3 auth; 4 roles and tenancy; 5 frontend base and CI.
6 GitHub App; 7 repository sync; 8 pull requests and diffs; 9 signed idempotent webhooks; 10 Celery jobs.
11 LLM providers; 12 static tools; 13 finding schema; 14 bug and security agents; 15 quality and performance; 16 LangGraph; 17 validation and summary.
18 indexing; 19 retrieval; 20 test generation; 21 dependencies; 22 fixes and GitHub comments; 23 playground.
24 dashboard and diff; 25 progress and notifications; 26 analytics and policies.
27 tests; 28 evaluations; 29 security and performance; 30 deployment and portfolio.

## Infrastructure (Day 2)
The lifespan owns one SQLAlchemy engine (connection pool) and one Redis client per process, and closes them on shutdown. Both connect lazily, so the API starts during an outage and reports it through `/ready`. Each request gets its own `AsyncSession`; the caller commits. The first migration only enables `vector`; tables arrive with their features.
