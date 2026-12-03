"""Adaptador do painel web: sessão do operador (SPE-01).

Contrato confirmado por login real (contracts/auth-api.md do painel):
``POST /api/v1/auth/login`` e ``/auth/refresh`` com ``camelCase`` e o papel
na raiz (``{accessToken, refreshToken, tokenType, expiresIn, role}``,
papéis canônicos ``admin`` e ``employee``); ``POST /auth/logout`` só com o
access token (204); ``GET /auth/me`` → ``{username, role}``.

O fluxo de tokens (rotação única, família, replay) é o mesmo de
``session.py``; aqui apenas a superfície muda.

``GET /tourists/interest-categories`` devolve o catálogo de categorias no
formato do painel (``{key, label}``) — proxy do endpoint interno do serviço
de catalog. As chaves são as mesmas usadas no campo ``categories`` de
pontos turísticos do painel (casefold do nome do tema).
"""

from __future__ import annotations

import os
from collections.abc import Callable

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from services.auth.app.api.panel_frontend import resolve_panel_user
from services.auth.app.api.session import (
    _can_login,
    _issue,
    _session,
)
from services.auth.app.core.deps import get_current_user, get_db, load_user
from services.auth.app.core.partners import get_partner_lookup
from services.auth.app.models.session import RefreshSession
from services.auth.app.models.user import User, UserRole
from shared.errors import ApiError
from shared.insights_client import notify_access
from shared.internal_client import call_internal
from shared.panel_contracts import PanelApiError

router = APIRouter(tags=["panel-session"])

PANEL_ROLES = {UserRole.admin, UserRole.employee}


class PanelLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=255)
    password: str


class PanelRefreshRequest(BaseModel):
    refreshToken: str


def _panel_role(role: UserRole) -> str:
    return "employee" if role == UserRole.employee else role.value


def _panel_response(db: Session, user: User) -> dict:
    token = _issue(db, user)
    return {
        "accessToken": token.access_token,
        "refreshToken": token.refresh_token,
        "tokenType": token.token_type,
        "expiresIn": token.expires_in,
        "role": _panel_role(user.role),
    }


def _panel_admitted(user: User, partner_lookup: Callable) -> bool:
    return user.role in PANEL_ROLES and _can_login(user, partner_lookup)


@router.post("/auth/login", openapi_extra={"security": []})
def panel_login(payload: PanelLoginRequest, db: Session = Depends(get_db)) -> dict:
    user = resolve_panel_user(db, username=payload.username)
    partner_lookup = get_partner_lookup()
    if user is not None and verify_panel_password(user, payload.password) and _panel_admitted(user, partner_lookup):
        response = _panel_response(db, user)
        notify_access(user.id, db=db)
        db.commit()
        return response
    if user is not None and user.role not in PANEL_ROLES:
        raise PanelApiError("forbidden", "Este perfil não acessa o painel.", 403)
    raise ApiError(code="invalid_credentials", message="Credenciais inválidas.", status_code=401)


def verify_panel_password(user: User, password: str) -> bool:
    from shared.security import verify_password  # noqa: PLC0415

    return verify_password(password, user.password_hash)


@router.post("/auth/refresh", openapi_extra={"security": []})
def panel_refresh(payload: PanelRefreshRequest, db: Session = Depends(get_db)) -> dict:
    session = _session(db, payload.refreshToken)
    user = db.scalar(select(User).where(User.id == session.user_id))
    partner_lookup = get_partner_lookup()
    if user is None or user.role not in PANEL_ROLES or not _can_login(user, partner_lookup):
        raise ApiError(code="invalid_refresh_token", message="Refresh token inválido.", status_code=401)
    # Rotação atômica idêntica a session.refresh (uso único; reuso revoga a família).
    from sqlalchemy.engine import CursorResult  # noqa: PLC0415

    result = db.execute(
        update(RefreshSession).where(
            RefreshSession.jti_hash == session.jti_hash, RefreshSession.revoked.is_(False),
        ).values(revoked=True)
    )
    assert isinstance(result, CursorResult)
    if result.rowcount != 1:
        db.execute(update(RefreshSession).where(
            RefreshSession.family_id == session.family_id
        ).values(revoked=True))
        db.commit()
        raise ApiError(code="invalid_refresh_token", message="Refresh token inválido.", status_code=401)
    response = _panel_response(db, user)
    db.commit()
    return response


@router.post("/auth/logout", status_code=204)
def panel_logout(claims: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    """Logout do painel: o corpo não carrega o refresh token, então encerra
    TODAS as famílias de sessão do operador (logout idempotente de acesso)."""
    db.execute(update(RefreshSession).where(
        RefreshSession.user_id == claims["sub"], RefreshSession.revoked.is_(False),
    ).values(revoked=True))
    db.commit()


@router.get("/auth/me")
def panel_me(claims: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    user = load_user(db, claims)
    return {"username": user.username or user.email, "role": _panel_role(user.role)}


def get_category_listing() -> Callable[[], dict]:
    """Consulta o catálogo de categorias do serviço de catalog (formato
    do painel: {key, label}; o interno devolve a lista pura)."""
    def lookup() -> dict:
        base = os.environ.get("CATALOG_SERVICE_URL", "http://catalog:8002")
        data = call_internal(base, "GET", "/internal/categories")
        items = data if isinstance(data, list) else data["items"]
        return {"categories": items}

    return lookup


@router.get("/tourists/interest-categories")
def interest_categories(listing: Callable[[], dict] = Depends(get_category_listing)) -> dict:
    return listing()


__all__ = ["router"]
