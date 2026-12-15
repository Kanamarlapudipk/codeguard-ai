# Database Design

## Core entities

- `users`
- `repositories`
- `pull_requests`
- `reviews`
- `review_findings`
- `refresh_tokens`
- `code_embeddings`
- `agent_executions`

All primary entities use UUID identifiers and timestamp columns. PostgreSQL enums are represented as constrained string values for migration portability.

## Ownership

- Repositories belong to users.
- Pull requests belong to repositories.
- Reviews belong to users and may reference repositories/pull requests.
- Findings and agent executions belong to reviews.
- Refresh tokens belong to users.

## Migrations

- `0001`: pgvector extension
- `0002`: core application tables
- `0003`: review and finding constraints plus owner/status indexes

## Retention

Redis keys hold only short-lived queues, replay dedupe and runtime progress. PostgreSQL remains the durable history source.
