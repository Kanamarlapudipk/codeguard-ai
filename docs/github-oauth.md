# GitHub OAuth Setup

## Application details

- Application name: `CodeGuard AI - Local`
- Homepage URL: `http://localhost:3000`
- Authorization callback URL: `http://localhost:3000/backend/api/v1/auth/github/callback`

For a production hostname, use `https://<frontend-host>/backend/api/v1/auth/github/callback`.

## Create the application

1. Sign in to GitHub.
2. Open **Settings > Developer settings > OAuth Apps**.
3. Select **New OAuth App**.
4. Enter application name `CodeGuard AI - Local`.
5. Enter homepage URL `http://localhost:3000`.
6. Enter callback URL `http://localhost:3000/backend/api/v1/auth/github/callback`.
7. Create the application.
8. Copy the Client ID.
9. Generate and copy a Client Secret.

## Configure CodeGuard

Add values only to the untracked root `.env`:

```dotenv
GITHUB_OAUTH_CLIENT_ID=<GitHub OAuth Client ID>
GITHUB_OAUTH_CLIENT_SECRET=<GitHub OAuth Client Secret>
GITHUB_OAUTH_REDIRECT_URI=http://localhost:3000/backend/api/v1/auth/github/callback
JWT_SECRET=<at-least-32-random-characters>
```

Restart the backend and frontend after configuration. Do not commit `.env`.

## Environment variables

- `GITHUB_OAUTH_CLIENT_ID`
- `GITHUB_OAUTH_CLIENT_SECRET`
- `GITHUB_OAUTH_REDIRECT_URI`
- `JWT_SECRET`

## Flow

1. The frontend requests `/api/v1/auth/github/login`.
2. The backend stores a random state in Redis for 10 minutes.
3. GitHub redirects to the frontend-proxied callback URL.
4. The callback validates state and exchanges the code for a GitHub token.
5. The backend fetches the GitHub profile and creates or updates the user.
6. The GitHub token is encrypted with Fernet before database storage.
7. Access and refresh JWT cookies are returned as HttpOnly cookies.
8. Logout clears the cookies and revokes the refresh token record.
