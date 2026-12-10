"""GitHub OAuth authentication endpoints.

The browser receives an HttpOnly session cookie. GitHub access tokens and the
Gemini API key never leave the server. API clients may still use a Bearer JWT.
"""
import asyncio
import uuid
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.security import (
    ConfigurationError,
    create_access_token,
    encrypt_token,
    verify_state_token,
)
from app.db.base import get_db
from app.models.user import GithubAccount, User
from app.schemas.common import MessageResponse
from app.services.github_service import (
    GitHubAuthError,
    build_oauth_url,
    exchange_code_for_token,
    get_authenticated_user,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _is_bootstrap_admin(github_username: str) -> bool:
    return github_username.lower() in settings.admin_github_usernames


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.SESSION_COOKIE_MAX_AGE,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite=settings.session_cookie_samesite,  # type: ignore[arg-type]
        path="/",
    )


@router.get("/github/login")
async def github_login():
    """Begin GitHub OAuth flow by returning the authorization URL."""
    if not settings.github_oauth_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured. Set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET.",
        )

    from app.core.security import generate_state_token

    state = generate_state_token()
    return {"authorization_url": build_oauth_url(state), "state": state}


def _callback_error_redirect(error: str, description: str) -> RedirectResponse:
    params = urlencode({"error": error, "error_description": description})
    return RedirectResponse(
        url=f"{settings.FRONTEND_URL.rstrip('/')}/auth/callback?{params}",
        status_code=status.HTTP_303_SEE_OTHER,
    )


@router.get("/github/callback")
async def github_callback(
    request: Request,
    code: str = Query(...),
    state: str = Query(...),
    format: str = Query("redirect", pattern="^(redirect|json)$"),
    db: AsyncSession = Depends(get_db),
):
    """Complete GitHub OAuth, create/update the user, and start a session."""
    if not verify_state_token(state):
        detail = "Invalid or expired OAuth state. Please start the login flow again."
        if format == "redirect":
            return _callback_error_redirect("invalid_state", detail)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)

    try:
        token_data = await exchange_code_for_token(code)
    except GitHubAuthError as exc:
        if format == "redirect":
            return _callback_error_redirect("oauth_exchange_failed", str(exc))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")
    expires_in = token_data.get("expires_in")
    token_scope = token_data.get("scope", "")
    if not access_token:
        detail = "Failed to obtain GitHub access token"
        if format == "redirect":
            return _callback_error_redirect("missing_token", detail)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)

    from datetime import datetime, timedelta, timezone
    token_expires_at = (
        datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
        if expires_in
        else None
    )

    try:
        gh_user = await get_authenticated_user(access_token)
    except GitHubAuthError as exc:
        if format == "redirect":
            return _callback_error_redirect("profile_fetch_failed", str(exc))
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    github_user_id = gh_user.get("id")
    github_username = gh_user.get("login")
    if not github_user_id or not github_username:
        raise HTTPException(status_code=502, detail="GitHub returned an incomplete profile")

    avatar_url = gh_user.get("avatar_url")
    email = gh_user.get("email") or f"{github_username}@users.noreply.github.com"

    try:
        encrypted_token = encrypt_token(access_token)
        encrypted_refresh = encrypt_token(refresh_token) if refresh_token else None
    except ConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )

    gh_result = await db.execute(
        select(GithubAccount).where(GithubAccount.github_user_id == github_user_id)
    )
    gh_account = gh_result.scalar_one_or_none()

    if gh_account:
        gh_account.access_token_encrypted = encrypted_token
        if encrypted_refresh is not None:
            gh_account.refresh_token_encrypted = encrypted_refresh
        gh_account.token_expires_at = token_expires_at
        gh_account.token_scope = token_scope
        gh_account.avatar_url = avatar_url
        gh_account.github_username = github_username
        gh_account.profile_url = gh_user.get("html_url")
        user_id = gh_account.user_id
        user_result = await db.execute(select(User).where(User.id == user_id))
        user = user_result.scalar_one()
    else:
        user_result = await db.execute(
            select(User).where(func.lower(User.email) == email.lower())
        )
        user = user_result.scalar_one_or_none()

        if user is None:
            user = User(email=email, username=github_username)
            db.add(user)
            try:
                await db.flush()
            except IntegrityError:
                # Concurrent first login for the same account.
                await db.rollback()
                user_result = await db.execute(
                    select(User).where(
                        (func.lower(User.email) == email.lower())
                        | (func.lower(User.username) == github_username.lower())
                    )
                )
                user = user_result.scalars().first()
                if user is None:
                    raise

        gh_account = GithubAccount(
            user_id=user.id,
            github_user_id=github_user_id,
            github_username=github_username,
            access_token_encrypted=encrypted_token,
            refresh_token_encrypted=encrypted_refresh,
            token_expires_at=token_expires_at,
            token_scope=token_scope,
            avatar_url=avatar_url,
            profile_url=gh_user.get("html_url"),
        )
        db.add(gh_account)
        user_id = user.id

    if _is_bootstrap_admin(github_username):
        user.is_admin = True

    await db.commit()

    if settings.APP_ENV.lower() != "test":
        from app.services.user_sync_service import run_post_auth_reconciliation

        asyncio.create_task(run_post_auth_reconciliation(user.id))

    jwt_token = create_access_token(
        data={"sub": str(user_id), "github_username": github_username}
    )

    if format == "json":
        response = Response()
        _set_session_cookie(response, jwt_token)
        return {
            "access_token": jwt_token,
            "token_type": "bearer",
            "github_username": github_username,
        }

    redirect = RedirectResponse(
        url=f"{settings.FRONTEND_URL.rstrip('/')}/auth/callback?connected=1",
        status_code=status.HTTP_303_SEE_OTHER,
    )
    _set_session_cookie(redirect, jwt_token)
    return redirect


@router.get("/me")
async def get_me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return the authenticated user's profile."""
    gh_result = await db.execute(
        select(GithubAccount).where(GithubAccount.user_id == current_user.id)
    )
    gh_account = gh_result.scalar_one_or_none()

    return {
        "id": str(current_user.id),
        "username": current_user.username,
        "email": current_user.email,
        "is_admin": current_user.is_admin,
        "github": {
            "connected": gh_account is not None,
            "username": gh_account.github_username if gh_account else None,
            "avatar_url": gh_account.avatar_url if gh_account else None,
            "profile_url": gh_account.profile_url if gh_account else None,
        },
        "capabilities": {
            "github_oauth": settings.github_oauth_configured,
            "webhooks": settings.webhook_configured,
            "ai_analysis": settings.ai_configured,
            "token_storage": settings.encryption_configured,
        },
    }


@router.post("/logout", response_model=MessageResponse)
async def logout(response: Response, current_user: User = Depends(get_current_user)):
    """Clear the session cookie. Clients should also discard Bearer tokens."""
    response.delete_cookie(
        settings.SESSION_COOKIE_NAME,
        path="/",
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite=settings.session_cookie_samesite,  # type: ignore[arg-type]
    )
    return {"message": "Logged out successfully"}
