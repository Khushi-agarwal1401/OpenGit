"""FastAPI dependency injection utilities."""
from datetime import datetime, timedelta, timezone
import uuid
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_access_token, decrypt_token, encrypt_token
from app.db.base import get_db
from app.models.user import GithubAccount, User
from app.services import github_service

security = HTTPBearer(auto_error=False)


def _extract_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials],
) -> Optional[str]:
    if credentials and credentials.credentials:
        return credentials.credentials
    return request.cookies.get(settings.SESSION_COOKIE_NAME)


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    token = _extract_token(request, credentials)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token claims")

    try:
        parsed_id = uuid.UUID(user_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token claims")

    result = await db.execute(select(User).where(User.id == parsed_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    return user


async def get_current_admin(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user


async def get_github_account(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> GithubAccount:
    result = await db.execute(
        select(GithubAccount).where(GithubAccount.user_id == current_user.id)
    )
    account = result.scalar_one_or_none()
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GitHub account not connected. Please complete GitHub OAuth.",
        )
    return account


async def ensure_valid_github_token(
    db: AsyncSession,
    account: GithubAccount,
    *,
    force_refresh: bool = False,
) -> str:
    """Return a usable GitHub token, refreshing expiring GitHub App tokens when available."""
    now = datetime.now(timezone.utc)
    expires_at = account.token_expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    needs_refresh = force_refresh or (
        expires_at is not None and expires_at <= now + timedelta(minutes=2)
    )
    if needs_refresh and account.refresh_token_encrypted:
        refresh_tok = decrypt_token(account.refresh_token_encrypted)
        refreshed = await github_service.refresh_access_token(refresh_tok)
        new_access = refreshed["access_token"]
        account.access_token_encrypted = encrypt_token(new_access)
        if refreshed.get("refresh_token"):
            account.refresh_token_encrypted = encrypt_token(refreshed["refresh_token"])
        if refreshed.get("expires_in"):
            account.token_expires_at = now + timedelta(seconds=int(refreshed["expires_in"]))
        await db.flush()
        return new_access

    return decrypt_token(account.access_token_encrypted)
