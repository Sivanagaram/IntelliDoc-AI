from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.security import (
    CurrentUser,
    bucket_limit,
    client_ip,
    get_current_user,
    rate_limit,
    rate_limiter,
)
from app.modules.auth import service
from app.modules.auth.schemas import AcceptInvitationIn, LoginIn, RefreshIn, RegisterIn, TokenPair, UserMe

router = APIRouter(prefix="/auth", tags=["auth"])


def _ua(request: Request) -> str | None:
    return request.headers.get("user-agent")


@router.post("/register", response_model=TokenPair, status_code=201,
             dependencies=[Depends(rate_limit("register"))])
async def register(body: RegisterIn, request: Request, s: AsyncSession = Depends(get_session)) -> TokenPair:
    return await service.register(s, org_name=body.org_name, full_name=body.full_name, email=body.email,
                                  password=body.password, user_agent=_ua(request), ip=client_ip(request))


@router.post("/login", response_model=TokenPair, dependencies=[Depends(rate_limit("login"))])
async def login(body: LoginIn, request: Request, s: AsyncSession = Depends(get_session)) -> TokenPair:
    ip = client_ip(request)
    rate_limiter.check("login_email", f"{ip}|{body.email.lower()}", bucket_limit("login_email"))
    return await service.login(s, email=body.email, password=body.password, user_agent=_ua(request),
                               ip=client_ip(request))


@router.post("/refresh", response_model=TokenPair, dependencies=[Depends(rate_limit("refresh"))])
async def refresh(body: RefreshIn, request: Request, s: AsyncSession = Depends(get_session)) -> TokenPair:
    return await service.refresh(s, token=body.refresh_token, user_agent=_ua(request), ip=client_ip(request))


@router.post("/logout", status_code=204)
async def logout(body: RefreshIn, user: CurrentUser = Depends(get_current_user),
                 s: AsyncSession = Depends(get_session)) -> Response:
    await service.logout(s, token=body.refresh_token, user_id=user.id)
    return Response(status_code=204)


@router.get("/me", response_model=UserMe)
async def me(user: CurrentUser = Depends(get_current_user), s: AsyncSession = Depends(get_session)) -> UserMe:
    return await service.me(s, user.id)


@router.post("/invitations/accept", response_model=TokenPair, dependencies=[Depends(rate_limit("register"))])
async def accept_invitation(body: AcceptInvitationIn, request: Request,
                            s: AsyncSession = Depends(get_session)) -> TokenPair:
    return await service.accept_invitation(s, token=body.token, full_name=body.full_name, password=body.password,
                                           user_agent=_ua(request), ip=client_ip(request))
