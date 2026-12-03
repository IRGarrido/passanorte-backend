"""Adaptador do painel web em gamification (SPE-05/06).

Contrato do painel (probe 2026-11):

- ``PATCH /api/v1/gamification/prizes/{id}`` → ajuste de estoque (RF20), a
  guarda é do backend (estoque ≥ 0; 422 caso contrário);
- ``POST /api/v1/gamification/redemptions/validate`` → preview SEM consumir
  (US1 — FR-003); ``codeStatus`` válido segue o contrato §2;
- ``POST /api/v1/gamification/redemptions`` → concessão (US2 — baixa de
  estoque e consumo do código no backend);
- ``GET /api/v1/gamification/pickup-spots`` → catálogo de pontos de
  retirada do papel (FR-010).

Papéis: administrador e funcionário do painel (o operador concede o brinde).
Recusas de negócio usam o corpo unificado do painel (PanelApiError): os
sub-casos de 409 distinguem-se pela mensagem ("already used" /
"insufficient prize stock" / "not completed" — assinaturas
documentadas em contracts/gamification-api.md do painel).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from services.gamification.app.models.route import Prize
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.gamification.app.core.deps import get_db, get_route_lookup, require_role
from services.gamification.app.models.audit import AuditLog
from services.gamification.app.models.enrollment import (
    CodeStatus,
    EnrollmentStatus,
    RedeemCode,
    RouteEnrollment,
)
from shared.audit import record_audit
from shared.errors import ApiError
from shared.panel_contracts import (
    numeric_id,
    panel_conflict,
    panel_not_found,
    panel_request_error,
)

panel_router = APIRouter(tags=["panel"])
internal_router = APIRouter(tags=["internal"])
require_operator = require_role("admin", "employee")
require_admin = require_role("admin")


class PrizeStockUpdate(BaseModel):
    stockQuantity: int


class RedemptionCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    spotId: int = Field(ge=1)


# --- internos (catálogo cria/ajusta/consulta o brinde da rota) -------------------

@internal_router.post("/internal/prizes", status_code=201)
def internal_create_prize(payload: dict, db: Session = Depends(get_db)) -> dict:
    name = payload.get("name")
    initial = payload.get("initial_stock", 0)
    if (not isinstance(name, str) or not name or not isinstance(initial, int)
            or isinstance(initial, bool) or initial < 0):
        raise ApiError("invalid_prize", "Corpo de brinde inválido.", 422)
    prize = Prize(name=name, stock_quantity=initial)
    db.add(prize)
    db.commit()
    return prize_body(prize)


@internal_router.get("/internal/prizes/{prize_id}")
def internal_get_prize(prize_id: str, db: Session = Depends(get_db)) -> dict:
    prize = _prize_by_id(db, prize_id)
    return prize_body(prize)


@internal_router.patch("/internal/prizes/{prize_id}")
def internal_update_prize(prize_id: str, payload: dict, db: Session = Depends(get_db)) -> dict:
    prize = _prize_by_id(db, prize_id, lock=True)
    stock = payload.get("stock_quantity")
    if not isinstance(stock, int) or isinstance(stock, bool) or stock < 0:
        raise ApiError("invalid_stock", "O estoque precisa ser um inteiro maior ou igual a zero.", 422)
    prize.stock_quantity = stock
    db.commit()
    return prize_body(prize)


def _prize_by_id(db: Session, prize_id: str, *, lock: bool = False) -> Prize:
    prize = db.get(Prize, prize_id, with_for_update=lock)
    if prize is None:
        raise panel_not_found("Brinde não encontrado.")
    return prize


def prize_body(prize: Prize) -> dict:
    return {"id": prize.id, "name": prize.name, "stock_quantity": int(prize.stock_quantity)}


# --- superfície do painel ---------------------------------------------------------

def get_numeric_spot_lookup() -> Callable[[int], dict | None]:
    """Dependência: resolve o ponto de retirada por id numérico do painel."""

    def fetch(spot_n: int) -> dict | None:
        from shared.settings import Settings  # noqa: PLC0415

        url = str(Settings.load().catalog_service_url)
        from shared.internal_client import call_internal  # noqa: PLC0415

        return call_internal(url, "GET", f"/internal/tourist-spots/numeric/{spot_n}", missing_ok=True)

    return fetch


def resolve_prize(db: Session, prize_n: int, *, lock: bool = False) -> Prize:
    for found in db.scalars(select(Prize)):
        if numeric_id(found.id) == prize_n:
            if lock:
                locked = db.get(Prize, found.id, with_for_update=True)
            else:
                locked = found
            if locked is None:
                break
            return locked
    raise panel_not_found("Brinde não encontrado.")


@panel_router.patch("/gamification/prizes/{prize_id}", dependencies=[Depends(require_admin)])
def update_prize_stock(prize_id: int, payload: PrizeStockUpdate, db: Session = Depends(get_db)) -> dict:
    if payload.stockQuantity < 0:
        raise panel_request_error("A quantidade informada não foi aceita — estoque não pode ser negativo.")
    prize = resolve_prize(db, prize_id, lock=True)
    prize.stock_quantity = payload.stockQuantity
    db.commit()
    return {"id": numeric_id(prize.id), "name": prize.name, "stockQuantity": int(prize.stock_quantity)}


def _issued_code(db: Session, code: str) -> RedeemCode:
    row = db.scalar(select(RedeemCode).where(RedeemCode.code == code))
    if row is None:
        raise panel_not_found("Código de resgate não encontrado — confira o código exibido no app do turista.")
    if row.status == CodeStatus.redeemed:
        raise panel_conflict("Este código já foi utilizado (already used).")
    return row


def _redemption_context(
    db: Session, payload: RedemptionCreate, route_lookup,
) -> tuple[RedeemCode, dict, Prize, str]:
    """Resolve código, rota (snapshot interno), brinde e status da inscrição."""
    code_row = _issued_code(db, payload.code)
    route = route_lookup(code_row.route_id)
    if route is None or route.is_removed or not route.is_active:
        raise panel_not_found("Rota do código não está disponível para concessão.")
    prize = db.get(Prize, code_row.prize_id)
    if prize is None:
        raise panel_not_found("Brinde da rota não encontrado.")
    enrollment = db.scalar(select(RouteEnrollment).where(
        RouteEnrollment.user_id == code_row.user_id, RouteEnrollment.route_id == code_row.route_id,
    ))
    # RouteEnrollment.status é String(16) com os valores de EnrollmentStatus —
    # o membro (subclass str) serializa como o valor no JSON do painel
    enrollment_status = enrollment.status if enrollment is not None else "not_enrolled"
    return code_row, {
        "id": route.id, "name": route.name, "numeric_id": numeric_id(route.id),
    }, prize, enrollment_status


@panel_router.post("/gamification/redemptions/validate", dependencies=[Depends(require_operator)])
def validate_redemption(
    payload: RedemptionCreate, route_lookup=Depends(get_route_lookup), db: Session = Depends(get_db),
) -> dict:
    """Validação SEM consumir: preview fiel do contrato §2 (200 mesmo quando
    o preview é inconsumível — a rede de desfecho é do painel)."""
    _code_row, route, prize, enrollment_status = _redemption_context(db, payload, route_lookup)
    return {
        "code": payload.code,
        "codeStatus": "valid",
        "route": {"id": route["numeric_id"], "name": route["name"]},
        "enrollmentStatus": enrollment_status,
        "prize": {
            "id": numeric_id(prize.id),
            "name": prize.name,
            "stockQuantity": int(prize.stock_quantity),
            "available": int(prize.stock_quantity) > 0,
        },
    }


@panel_router.post("/gamification/redemptions", status_code=201, dependencies=[Depends(require_operator)])
def concede_redemption(
    payload: RedemptionCreate, claims: dict = Depends(require_operator), db: Session = Depends(get_db),
    spot_snapshot=Depends(get_numeric_spot_lookup), route_lookup=Depends(get_route_lookup),
) -> dict:
    # O ponto de retirada precisa existir (código não é consumido em falha).
    snapshot = spot_snapshot(payload.spotId)
    if snapshot is None:
        raise panel_not_found("Ponto de retirada inválido (o código não foi consumido).")
    code_row, route, prize, enrollment_status = _redemption_context(db, payload, route_lookup)
    if enrollment_status != EnrollmentStatus.completed.value:
        raise panel_conflict("Concessão recusada: rota not completed pelo turista (o código permanece válido).")
    if not int(prize.stock_quantity) > 0:
        raise panel_conflict("Concessão recusada: insufficient prize stock (o código permanece válido).")
    prize.stock_quantity = int(prize.stock_quantity) - 1
    now = datetime.now(UTC)
    code_row.status = CodeStatus.redeemed
    code_row.redeemed_at = now
    record_audit(db, AuditLog, actor_id=claims["sub"], action="concede_redemption",
                 entity="redeem_codes", entity_id=code_row.id)
    used_at = now.isoformat()
    db.commit()
    return {
        "code": payload.code,
        "prize": {"id": numeric_id(prize.id), "name": prize.name, "stockQuantity": int(prize.stock_quantity)},
        "routeId": route["numeric_id"],
        "touristId": numeric_id(code_row.user_id),
        "pickupSpotId": payload.spotId,
        "concededBy": claims["sub"],
        "usedAt": used_at,
    }


@panel_router.get("/gamification/pickup-spots", dependencies=[Depends(require_operator)])
def pickup_spots(spot_lookup=Depends(get_numeric_spot_lookup)) -> dict:
    from shared.internal_client import call_internal  # noqa: PLC0415
    from shared.settings import Settings  # noqa: PLC0415

    data = call_internal(str(Settings.load().catalog_service_url), "GET", "/internal/tourist-spots")
    return {"items": [{"id": numeric_id(item["id"]), "name": item["name"]} for item in data["items"]]}
