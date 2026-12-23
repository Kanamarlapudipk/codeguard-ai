from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    create_access_token,
    create_refresh_token,
    encrypt_secret,
    generate_state,
    get_current_user,
    refresh_token_hash,
    verify_jwt,
)
from app.db.session import get_session
from app.integrations.github import GitHubClient, exchange_oauth_code
from app.models import RefreshToken, User
from app.services.oauth_state import (
    clear_oauth_state,
    consume_oauth_state,
    store_oauth_state,
)

router = APIRouter(prefix="/auth", tags=["auth"])
CurrentUser = Annotated[dict[str, str], Depends(get_current_user)]


@router.get("/session")
async def auth_session(
    user: CurrentUser,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> dict[str, str | None]:
    user_row = await session.get(User, UUID(user["id"]))
    if user_row is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return {
        "id": str(user_row.id),
        "username": user_row.username,
        "avatar_url": user_row.avatar_url,
    }


class LoginResponse(BaseModel):
    authorization_url: str
    state: str


@router.get("/github/login", response_model=LoginResponse)
async def github_login(
    request: Request,
    response: Response,
) -> LoginResponse:
    settings = request.app.state.settings

    if (
        not settings.github_oauth_client_id.strip()
        or not settings.github_oauth_client_secret.get_secret_value().strip()
        or not settings.github_oauth_redirect_uri.strip()
    ):
        raise HTTPException(
            status_code=503,
            detail="GitHub OAuth is not configured",
        )

    state = generate_state()

    await store_oauth_state(
        request,
        response,
        state,
        secure=settings.app_env == "production",
    )

    params = urlencode(
        {
            "client_id": settings.github_oauth_client_id,
            "redirect_uri": settings.github_oauth_redirect_uri,
            "scope": "read:user public_repo",
            "state": state,
        }
    )

    return LoginResponse(
        authorization_url=(f"https://github.com/login/oauth/authorize?{params}"),
        state=state,
    )


@router.get("/github/callback")
async def github_callback(
    request: Request,
    code: str,
    state: str,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> RedirectResponse:
    settings = request.app.state.settings

    await consume_oauth_state(
        request,
        state,
    )
    token = await exchange_oauth_code(
        code,
        settings.github_oauth_client_id,
        settings.github_oauth_client_secret.get_secret_value(),
    )
    profile = await GitHubClient(token).get_user()
    existing = await session.scalar(select(User).where(User.github_id == int(profile["id"])))
    if existing is None:
        existing = User(
            id=uuid4(),
            github_id=int(profile["id"]),
            username=str(profile["login"]),
            email=profile.get("email"),
            avatar_url=profile.get("avatar_url"),
        )
        session.add(existing)
    else:
        existing.username = str(profile["login"])
        existing.email = profile.get("email")
        existing.avatar_url = profile.get("avatar_url")
    await session.commit()
    subject = str(existing.id)
    secret = settings.jwt_secret.get_secret_value()
    access_token = create_access_token(subject, secret, settings.jwt_access_minutes)
    refresh_token = create_refresh_token(subject, secret, settings.jwt_refresh_days)
    frontend_url = str(request.app.state.settings.allowed_origins).split(",")[0].strip("/")
    existing.github_access_token_encrypted = encrypt_secret(
        token,
        secret,
    )
    refresh_hash = refresh_token_hash(refresh_token)
    session.add(
        RefreshToken(
            id=uuid4(),
            user_id=existing.id,
            token_hash=refresh_hash,
            expires_at=datetime.now(UTC) + timedelta(days=settings.jwt_refresh_days),
        )
    )
    await session.commit()
    response = RedirectResponse(url=f"{frontend_url}/callback", status_code=302)
    secure = settings.app_env == "production"
    response.set_cookie(
        "codeguard_access_token",
        access_token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=settings.jwt_access_minutes * 60,
        path="/",
    )
    response.set_cookie(
        "codeguard_refresh_token",
        refresh_token,
        httponly=True,
        secure=secure,
        samesite="lax",
        max_age=settings.jwt_refresh_days * 24 * 60 * 60,
        path="/",
    )
    clear_oauth_state(
        response,
        secure=secure,
    )

    return response


class RefreshRequest(BaseModel):
    refresh_token: str


@router.post("/refresh")
async def refresh(
    request: Request,
    body: RefreshRequest,
    session: AsyncSession = Depends(get_session),  # noqa: B008
) -> dict[str, str]:
    settings = request.app.state.settings
    claims = verify_jwt(body.refresh_token, settings.jwt_secret.get_secret_value(), "refresh")
    token_hash = refresh_token_hash(body.refresh_token)
    if await request.app.state.resources.redis.get(f"auth:refresh:revoked:{token_hash}"):
        raise HTTPException(status_code=401, detail="Refresh token revoked")
    stored = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    if stored is None or stored.revoked_at is not None or stored.expires_at < datetime.now(UTC):
        raise HTTPException(status_code=401, detail="Refresh token revoked")
    stored.revoked_at = datetime.now(UTC)
    await session.commit()
    return {
        "access_token": create_access_token(
            str(claims["sub"]), settings.jwt_secret.get_secret_value(), settings.jwt_access_minutes
        )
    }


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


@router.post("/logout")
async def logout(request: Request, body: LogoutRequest, response: Response) -> dict[str, str]:
    refresh_token = body.refresh_token or request.cookies.get("codeguard_refresh_token")
    access_token = request.cookies.get("codeguard_access_token")
    resources = getattr(request.app.state, "resources", None)
    if resources is not None:
        if refresh_token:
            token_hash = refresh_token_hash(refresh_token)
            await resources.redis.set(
                f"auth:refresh:revoked:{token_hash}", "1", ex=30 * 24 * 60 * 60
            )
        if access_token:
            try:
                claims = verify_jwt(
                    access_token,
                    request.app.state.settings.jwt_secret.get_secret_value(),
                )
                jti = str(claims.get("jti", ""))
                if jti:
                    await resources.redis.set(
                        f"auth:access:revoked:{jti}",
                        "1",
                        ex=request.app.state.settings.jwt_access_minutes * 60,
                    )
            except HTTPException:
                pass
    response.delete_cookie("codeguard_access_token", path="/")
    response.delete_cookie("codeguard_refresh_token", path="/")
    return {"status": "logged_out"}
