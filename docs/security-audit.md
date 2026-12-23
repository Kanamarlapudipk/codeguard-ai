# CodeGuard AI Security Audit

## Resolved findings

| Severity | Finding | Resolution |
|---|---|---|
| Critical | Predictable JWT signing secret | Production settings now require a JWT secret of at least 32 characters and reject placeholders. |
| High | OAuth tokens in callback URL | Callback redirects do not include tokens. Tokens are issued as HttpOnly backend cookies. |
| Medium | JavaScript-readable authentication cookies | Frontend JavaScript no longer creates or reads authentication cookies. |
| Medium | Ownerless webhook reviews | Webhook reviews require a connected repository and are assigned to the repository owner. Protected review routes verify database ownership fail closed. |

## Additional controls

- GitHub webhook delivery deduplication uses `X-Github-Delivery`.
- Webhook payload HMAC-SHA256 verification uses constant-time comparison.
- OAuth state is stored in Redis and consumed once.
- Refresh tokens are stored by hash and can be revoked.
- GitHub OAuth access tokens are encrypted at rest using Fernet.
- Normal API responses include CSP, nosniff, frame denial, referrer policy and permissions policy.
- Cross-origin CORS rejects wildcard credentials.
- Repository content is marked as untrusted in RAG context assembly.
- Worker and review API never execute fetched repository code.

## External verification still required

- Live GitHub OAuth application and callback.
- Live GitHub App/repository permissions.
- Live webhook delivery and signature.
- Live GitHub review-comment publishing authorization.
- Real external LLM/Ollama provider metrics.
