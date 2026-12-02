"""Adaptador do painel web: gestão de funcionários (US/FR da SPE-02).

Contrato do painel (contratos/employees-api.md, probe 2026-11-06):

- ``GET /api/v1/employees`` → ``{items: EmployeeView[], total}``;
- ``POST /api/v1/employees`` → 201 com ``initialPassword`` exibido uma única
  vez (credencial gerada pelo backend — o painel nunca envia senha/papel);
- ``PATCH /api/v1/employees/{id}`` → reativação via ``status: "active"``
  (única constante aceita) e edição cadastral parcial;
- ``POST /api/v1/employees/{id}/revoke`` → 204; revogação idempotente.

Identificadores: o painel exige inteiros positivos; a conversão de/para o id
interno (UUID) usa ``shared.panel_contracts.numeric_id``. O corpo de erro é
o unificado do painel (``shared.panel_contracts.PanelApiError``).
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.auth.app.core.deps import get_db, load_user, require_role
from services.auth.app.models.audit import AuditLog
from services.auth.app.models.session import RefreshSession
from services.auth.app.models.user import User, UserRole
from shared.audit import record_audit
from shared.panel_contracts import numeric_id, panel_conflict, panel_not_found
from shared.security import hash_password

router = APIRouter(tags=["panel-employees"])
require_admin = require_role(UserRole.admin)

STATUS_ACTIVE = "active"
STATUS_REVOKED = "revoked"


class EmployeeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=3, max_length=100)


class EmployeeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    username: str | None = Field(default=None, min_length=3, max_length=100)
    status: str | None = None


def _status(user: User) -> str:
    return STATUS_ACTIVE if user.is_active else STATUS_REVOKED


def _view(user: User) -> dict:
    from shared.panel_contracts import iso_or_none  # noqa: PLC0415

    return {
        "id": numeric_id(user.id),
        "name": user.name,
        "username": user.username or "",
        "status": _status(user),
        "createdAt": iso_or_none(user.created_at),
        "updatedAt": iso_or_none(user.updated_at),
    }


def _employees(db: Session):
    return db.scalars(select(User).where(User.role == UserRole.employee))


def _employee_by_numeric(db: Session, employee_id: int, *, lock: bool = False) -> User:
    for found in db.scalars(select(User).where(User.role == UserRole.employee)):
        if numeric_id(found.id) == employee_id:
            if lock:
                locked = db.get(User, found.id, with_for_update=True)
            else:
                locked = found
            if locked is None:
                break
            return locked
    raise panel_not_found("Funcionário não encontrado.")


def _ensure_username_free(db: Session, username: str, *, exclude_id: str | None = None) -> None:
    query = select(User).where(User.role == UserRole.employee, User.username.is_not(None))
    for user in db.scalars(query):
        if user.id != exclude_id and user.username and user.username.casefold() == username.casefold():
            raise panel_conflict("Nome de usuário já cadastrado.")


def _revoke_sessions(db: Session, user_id: str) -> None:
    db.query(RefreshSession).filter(RefreshSession.user_id == user_id).update({"revoked": True})


@router.get("/employees", dependencies=[Depends(require_admin)])
def list_employees(db: Session = Depends(get_db)) -> dict:
    users = sorted(_employees(db), key=lambda user: user.name.casefold())
    return {"items": [_view(user) for user in users], "total": len(users)}


@router.post("/employees", status_code=201)
def create_employee(
    payload: EmployeeCreate, claims: dict = Depends(require_admin), db: Session = Depends(get_db),
) -> dict:
    _ensure_username_free(db, payload.username)
    initial_password = secrets.token_urlsafe(12)
    user = User(
        role=UserRole.employee,
        name=payload.name,
        surname="",
        username=payload.username,
        email=f"{payload.username.casefold()}@panel.passanorte",
        password_hash=hash_password(initial_password),
        country_of_origin="Brasil",
    )
    db.add(user)
    db.flush()
    record_audit(db, AuditLog, actor_id=claims["sub"], action="create_panel_employee",
                 entity="users", entity_id=user.id)
    db.commit()
    return {**_view(user), "initialPassword": initial_password}


@router.patch("/employees/{employee_id}")
def update_employee(
    employee_id: int, payload: EmployeeUpdate, claims: dict = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if payload.status is not None and payload.status != STATUS_ACTIVE:
        # Contrato do painel: revogação é pelo endpoint dedicado; o PATCH
        # só aceita a constante de reativação.
        raise panel_conflict("Somente a reativação (status: \"active\") é aceita neste endpoint.")
    user = _employee_by_numeric(db, employee_id, lock=True)
    if payload.name is not None:
        user.name = payload.name
    if payload.username is not None:
        _ensure_username_free(db, payload.username, exclude_id=user.id)
        user.username = payload.username
    if payload.status == STATUS_ACTIVE and not user.is_active:
        user.is_active = True
    record_audit(db, AuditLog, actor_id=claims["sub"], action="update_panel_employee",
                 entity="users", entity_id=user.id)
    db.commit()
    return _view(user)


@router.post("/employees/{employee_id}/revoke", status_code=204)
def revoke_employee(employee_id: int, claims: dict = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    user = _employee_by_numeric(db, employee_id, lock=True)
    if user.is_active:
        user.is_active = False
        user.updated_at = datetime.now(UTC)
        _revoke_sessions(db, user.id)
        record_audit(db, AuditLog, actor_id=claims["sub"], action="revoke_panel_employee",
                     entity="users", entity_id=user.id)
    db.commit()


# Guardas usados pelo router de sessão do painel (panel_session.py).
def resolve_panel_user(db: Session, *, username: str) -> User | None:
    """Resolve o operador do painel: ``username`` para funcionários ou
    e-mail para administradores (o painel exibe apenas ``username``)."""
    if "@" in username:
        from sqlalchemy import func  # noqa: PLC0415

        return db.scalar(select(User).where(func.lower(User.email) == username.casefold(),
                                            User.role == UserRole.admin))
    for user in _employees(db):
        if user.username and user.username.casefold() == username.casefold():
            return user
    return None


__all__ = ["load_user", "resolve_panel_user", "router"]
