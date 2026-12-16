# API Reference

The FastAPI OpenAPI specification is available at `/docs` and `/openapi.json`.

## Public

- `GET /api/v1/health`
- `GET /api/v1/ready`
- `GET /api/v1/auth/github/login`
- `GET /api/v1/auth/github/callback`
- `POST /api/v1/auth/refresh`
- `POST /api/v1/auth/logout`

## Authenticated

- `GET /api/v1/auth/session`
- `GET /api/v1/repositories`
- `GET /api/v1/repositories/{owner}/{repo}`
- `GET /api/v1/pull-requests/{owner}/{repo}`
- `GET /api/v1/pull-requests/{owner}/{repo}/{number}/files`
- `GET /api/v1/reviews`
- `POST /api/v1/reviews`
- `GET /api/v1/reviews/{review_id}`
- `GET /api/v1/reviews/{review_id}/findings`
- `POST /api/v1/reviews/{review_id}/cancel`
- `POST /api/v1/reviews/{review_id}/publish`
- `GET /api/v1/reviews/{review_id}/export?format=json|markdown`
- `GET /api/v1/reviews/{review_id}/events`

## Webhooks

- `POST /api/v1/webhooks/github`

Webhook requests require `X-Hub-Signature-256`, `X-Github-Event` and `X-Github-Delivery`. The signing secret is `GITHUB_WEBHOOK_SECRET`.
