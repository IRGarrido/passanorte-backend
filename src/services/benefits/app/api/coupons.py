import os
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from services.benefits.app.api.partners import get_db, lookup_partner
from services.benefits.app.models import Coupon, Partner, Redemption
from services.benefits.app.schemas.coupons import (
    CouponInput,
    CouponList,
    CouponUpdate,
    CouponView,
    RedemptionList,
    RedemptionView,
    ValidationInput,
    ValidationView,
)
from services.benefits.app.use_cases.coupons import audit, coupon_view, redeem, redemption_view, validate
from shared.errors import ApiError
from shared.internal_client import call_internal
from shared.rbac import require_role

router = APIRouter(tags=["coupons"], responses={
    401: {"description": "Autenticação necessária"}, 403: {"description": "Perfil ou parceiro sem permissão"},
    404: {"description": "Cupom ou código inexistente"},
    409: {"description": "Saldo insuficiente, esgotado, inativo, duplicado ou conflito de idempotência"},
    503: {"description": "Auth indisponível; nenhuma validação realizada"},
})
admin = require_role("admin")
tourist = require_role("tourist")


def get_panel_lookup() -> Callable[[str], dict | None]:
    def lookup(user_id: str) -> dict | None:
        return call_internal(os.environ.get("AUTH_SERVICE_URL", "http://auth:8001"), "GET",
                             f"/internal/panel-users/{user_id}", missing_ok=True)
    return lookup


def require_active(partner: Partner) -> None:
    if not partner.is_active:
        raise ApiError("inactive_partner", "Parceiro inativo.", 409)


def locked_coupon(db: Session, coupon_id: str) -> tuple[Coupon, Partner]:
    partner_id = db.scalar(select(Coupon.partner_id).where(Coupon.id == coupon_id))
    if partner_id is None:
        raise ApiError("not_found", "Cupom não encontrado.", 404)
    partner = lookup_partner(db, partner_id)
    coupon = db.get(Coupon, coupon_id, with_for_update=True)
    assert coupon is not None
    return coupon, partner


@router.post("/coupons", response_model=CouponView, status_code=201)
def create_coupon(payload: CouponInput, claims: dict = Depends(admin), db: Session = Depends(get_db)) -> dict:
    partner = lookup_partner(db, payload.partner_id)
    require_active(partner)
    coupon = Coupon(**payload.model_dump())
    db.add(coupon)
    db.flush()
    audit(db, claims["sub"], "create_coupon", coupon, {"after": coupon_view(coupon, partner)})
    db.commit()
    return coupon_view(coupon, partner)


@router.patch("/coupons/{coupon_id}", response_model=CouponView)
def update_coupon(
    coupon_id: str, payload: CouponUpdate, claims: dict = Depends(admin), db: Session = Depends(get_db),
) -> dict:
    coupon, partner = locked_coupon(db, coupon_id)
    fields = payload.model_dump(exclude_none=True)
    if fields.get("is_active") is True:
        require_active(partner)
    before = coupon_view(coupon, partner)
    for field, value in fields.items():
        setattr(coupon, field, value)
    audit(db, claims["sub"], "update_coupon", coupon, {"before": before, "after": coupon_view(coupon, partner)})
    db.commit()
    return coupon_view(coupon, partner)


@router.delete("/coupons/{coupon_id}", status_code=204)
def disable_coupon(coupon_id: str, claims: dict = Depends(admin), db: Session = Depends(get_db)) -> None:
    update_coupon(coupon_id, CouponUpdate(is_active=False), claims, db)


@router.get("/admin/coupons", response_model=CouponList, dependencies=[Depends(admin)])
def admin_coupons(db: Session = Depends(get_db)) -> dict:
    rows = db.execute(select(Coupon, Partner).join(Partner).order_by(Coupon.title, Coupon.id))
    return {"items": [coupon_view(coupon, partner) for coupon, partner in rows]}


@router.get("/coupons", response_model=CouponList)
def list_coupons(claims: dict = Depends(tourist), db: Session = Depends(get_db)) -> dict:
    redeemed = set(db.scalars(select(Redemption.coupon_id).where(Redemption.tourist_id == claims["sub"])))
    rows = db.execute(select(Coupon, Partner).join(Partner).where(
        Coupon.is_active.is_(True), Partner.is_active.is_(True),
    ).order_by(Coupon.title, Coupon.id))
    return {"items": [coupon_view(coupon, partner, coupon.id in redeemed) for coupon, partner in rows]}


@router.get("/coupons/{coupon_id}", response_model=CouponView)
def get_coupon(
    coupon_id: str, claims: dict = Depends(require_role("admin", "tourist")), db: Session = Depends(get_db),
) -> dict:
    row = db.execute(select(Coupon, Partner).join(Partner).where(Coupon.id == coupon_id)).first()
    if row is None or (claims["role"] == "tourist" and (not row[0].is_active or not row[1].is_active)):
        raise ApiError("not_found", "Cupom não encontrado.", 404)
    redeemed = db.scalar(select(Redemption.id).where(
        Redemption.tourist_id == claims["sub"], Redemption.coupon_id == coupon_id,
    )) is not None
    return coupon_view(row[0], row[1], redeemed)


@router.post("/coupons/{coupon_id}/redemptions", response_model=RedemptionView, status_code=201,
             responses={200: {"description": "Operação já confirmada; nenhum novo débito", "model": RedemptionView}})
def redeem_coupon(
    coupon_id: str, response: Response,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")],
    claims: dict = Depends(tourist), db: Session = Depends(get_db),
) -> dict:
    redemption, created = redeem(db, claims["sub"], coupon_id, idempotency_key)
    db.commit()
    response.status_code = 201 if created else 200
    return redemption_view(redemption)


@router.get("/me/coupons", response_model=RedemptionList)
def my_coupons(claims: dict = Depends(tourist), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(Redemption).where(Redemption.tourist_id == claims["sub"])
                      .order_by(Redemption.issued_at.desc(), Redemption.id))
    return {"items": [redemption_view(row) for row in rows]}


@router.post("/coupon-validations", response_model=ValidationView)
def validate_coupon(
    payload: ValidationInput, claims: dict = Depends(require_role("admin", "supplier")),
    db: Session = Depends(get_db), lookup: Callable[[str], dict | None] = Depends(get_panel_lookup),
) -> dict:
    actor = lookup(claims["sub"])
    if actor is None or actor.get("id") != claims["sub"] or actor.get("role") != claims["role"]:
        raise ApiError("invalid_validator", "Vínculo do validador inválido.", 403)
    result = validate(db, payload.code.upper(), actor)
    db.commit()
    return result
