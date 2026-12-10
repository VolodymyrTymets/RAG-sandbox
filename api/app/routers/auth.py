"""The /auth routes: sign-in, refresh, sign-out and password change. Tasks: 7.3 to 7.5, RAG-1.1 (ADR-107)."""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.security import TokenClaims
from app.dependencies import (
    RefreshCredentials,
    current_account,
    get_password_auth_service,
    get_token_service,
    refresh_credentials,
)
from app.schemas.auth.auth import ChangePasswordInput, SignInInput, TokenResponse
from app.services.auth.password_auth import PasswordAuthService
from app.services.auth.tokens import TokenService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/sign-in", response_model=TokenResponse)
async def sign_in(
    body: SignInInput,
    session: Annotated[AsyncSession, Depends(get_session)],
    password_auth: Annotated[PasswordAuthService, Depends(get_password_auth_service)],
    tokens: Annotated[TokenService, Depends(get_token_service)],
) -> TokenResponse:
    """Exchange an email and a password for an access and a refresh token; every failure is 401 INVALID_CREDENTIALS."""
    credential = await password_auth.find_credential(body.email)
    # End the read before the slow Argon2 check: this route is unauthenticated, and a connection held through the hash would let a flood of
    # calls occupy the whole pool. Nothing is written yet; `tokens.issue` starts a new transaction.
    await session.rollback()
    account_id = await password_auth.check(credential, body.password)
    pair = await tokens.issue(account_id)
    await session.commit()
    return TokenResponse(
        access_token=pair.access_token, refresh_token=pair.refresh_token
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    # Listed before the session so that a bad token is a 401 even with no database (routes-convention 4).
    credentials: Annotated[RefreshCredentials, Depends(refresh_credentials)],
    session: Annotated[AsyncSession, Depends(get_session)],
    tokens: Annotated[TokenService, Depends(get_token_service)],
) -> TokenResponse:
    """Exchange the refresh token in `x-refresh-token` for a new pair; the old refresh token stops working. Any failure is 401 UNAUTHORIZED."""
    pair = await tokens.rotate(credentials.account_id, credentials.token)
    # A rejected token never reaches the commit, so a failed rotation leaves the stored hash as it was.
    await session.commit()
    return TokenResponse(
        access_token=pair.access_token, refresh_token=pair.refresh_token
    )


@router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
async def sign_out(
    claims: Annotated[TokenClaims, Depends(current_account)],
    session: Annotated[AsyncSession, Depends(get_session)],
    tokens: Annotated[TokenService, Depends(get_token_service)],
) -> None:
    """End the caller's session: the refresh token is cleared. The access token works until it expires."""
    await tokens.revoke(claims.account_id)
    await session.commit()


@router.post("/password/change", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: ChangePasswordInput,
    # Listed before the session and the service so that a bad token is a 401 even with an invalid body or no database (routes-convention 4).
    claims: Annotated[TokenClaims, Depends(current_account)],
    session: Annotated[AsyncSession, Depends(get_session)],
    password_auth: Annotated[PasswordAuthService, Depends(get_password_auth_service)],
) -> None:
    """Replace the caller's password. The refresh token stops working; the account signs in again.

    A wrong current password, an account with no password, and a deleted account are 401 INVALID_CREDENTIALS.
    """
    credential = await password_auth.find_credential_for_account(claims.account_id)
    # End the read before the two slow Argon2 steps inside `change`: a connection held through them would let a caller with a valid token
    # occupy the pool. Nothing is written yet; `change` starts a new transaction and its UPDATE is conditional on the hash it read.
    await session.rollback()
    await password_auth.change(credential, body.current_password, body.new_password)
    await session.commit()
