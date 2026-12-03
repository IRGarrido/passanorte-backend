import secrets
from datetime import UTC, datetime
from uuid import uuid4

import segno
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from services.benefits.app.api.rewards import balance
from services.benefits.app.models import Coupon, LedgerEntry, Partner, PartnerAuditLog, Redemption
from services.benefits.app.models.ledger import Wallet
from shared.audit import record_audit
from shared.errors import ApiError
from shared.messaging import enqueue


def coupon_view(coupon: Coupon, partner: Partner, redeemed: bool = False) -> dict:
    return {field: getattr(coupon, field) for field in (
        "id", "partner_id", "title", "benefit", "conditions", "cost", "availability", "is_active",
    )} | {"partner_name": partner.name, "partner_cnpj": partner.cnpj, "already_redeemed": redeemed,
         "redeemable": coupon.is_active and partner.is_active and coupon.availability > 0 and not redeemed}


def redemption_view(redemption: Redemption) -> dict:
    return {field: getattr(redemption, field) for field in (
        "id", "coupon_id", "partner_id", "code", "snapshot", "cost", "balance_after",
        "issued_at", "used_at", "validated_by",
    )} | {"status": "used" if redemption.used_at else "available",
         "qr_svg": segno.make(redemption.code, micro=False).svg_inline(scale=4)}


def audit(db: Session, actor: str, action: str, entity: Coupon | Redemption, payload: dict | None = None) -> None:
    db.flush()
    record_audit(db, PartnerAuditLog, actor_id=actor, action=action,
                 entity=entity.__tablename__, entity_id=entity.id, payload=payload)


def redeem(db: Session, tourist_id: str, coupon_id: str, key: str) -> tuple[Redemption, bool]:
    # All economic writers lock the wallet first. Catalog writes lock partner then coupon.
    insert = postgres_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    db.execute(insert(Wallet).values(tourist_id=tourist_id).on_conflict_do_nothing())
    db.scalar(select(Wallet).where(Wallet.tourist_id == tourist_id).with_for_update())
    prior = db.scalar(select(Redemption).where(
        Redemption.tourist_id == tourist_id, Redemption.idempotency_key == key,
    ))
    if prior:
        if prior.coupon_id != coupon_id:
            raise ApiError("idempotency_conflict", "Chave já usada para outro cupom.", 409)
        return prior, False
    partner_id = db.scalar(select(Coupon.partner_id).where(Coupon.id == coupon_id))
    if partner_id is None:
        raise ApiError("not_found", "Cupom não encontrado.", 404)
    partner = db.get(Partner, partner_id, with_for_update=True)
    coupon = db.get(Coupon, coupon_id, with_for_update=True)
    assert partner is not None and coupon is not None
    if db.scalar(select(Redemption.id).where(
        Redemption.tourist_id == tourist_id, Redemption.coupon_id == coupon_id,
    )):
        raise ApiError("already_redeemed", "Cupom já resgatado.", 409)
    if not partner.is_active or not coupon.is_active:
        raise ApiError("inactive_coupon", "Cupom ou parceiro inativo.", 409)
    if coupon.availability < 1:
        raise ApiError("sold_out", "Cupom esgotado.", 409)
    available = balance(db, tourist_id)
    if available < coupon.cost:
        raise ApiError("insufficient_balance", "Saldo insuficiente.", 409)
    now = datetime.now(UTC)
    redemption = Redemption(
        tourist_id=tourist_id, coupon_id=coupon.id, partner_id=partner.id, idempotency_key=key,
        code=secrets.token_hex(16).upper(), snapshot={
            "title": coupon.title, "benefit": coupon.benefit, "conditions": coupon.conditions,
            "partner_name": partner.name, "partner_cnpj": partner.cnpj,
        }, cost=coupon.cost, balance_after=available - coupon.cost, issued_at=now,
    )
    db.add(redemption)
    db.flush()
    coupon.availability -= 1
    db.add(LedgerEntry(id=str(uuid4()), tourist_id=tourist_id, amount=-coupon.cost,
                       source_type="coupon_redemption", source_id=redemption.id, occurred_at=now))
    audit(db, tourist_id, "redeem_coupon", redemption,
          {"cost": coupon.cost, "coupon_id": coupon.id, "balance_after": redemption.balance_after})
    data = {"redemption_id": redemption.id, "coupon_id": coupon.id, "partner_id": partner.id,
            "user_id": tourist_id, "amount": coupon.cost, "occurred_at": now.isoformat()}
    enqueue(db, "guarana.debited", data)
    enqueue(db, "coupon.redeemed", data)
    return redemption, True


def validate(db: Session, code: str, actor: dict) -> dict:
    if not actor.get("is_active") or actor.get("role") not in {"admin", "supplier"}:
        raise ApiError("inactive_validator", "Validador inativo ou sem permissão.", 403)
    # Partner is immutable on a coupon and captured at issue time; lock in the same order as redemption.
    partner_id = db.scalar(select(Redemption.partner_id).where(Redemption.code == code))
    if partner_id is None:
        raise ApiError("invalid_code", "Código inexistente.", 404)
    partner = db.get(Partner, partner_id, with_for_update=True)
    assert partner is not None
    if actor["role"] == "supplier":
        if actor.get("partner_id") != partner_id:
            raise ApiError("wrong_partner", "Código de outro parceiro.", 403)
        if not partner.is_active:
            raise ApiError("inactive_partner", "Parceiro inativo; solicite validação administrativa.", 403)
    redemption = db.scalar(select(Redemption).where(Redemption.code == code).with_for_update())
    assert redemption is not None
    if redemption.used_at is not None:
        raise ApiError("already_used", "Código já utilizado.", 409)
    now = datetime.now(UTC)
    redemption.used_at, redemption.validated_by = now, actor["id"]
    audit(db, actor["id"], "validate_coupon", redemption,
          {"before": "available", "after": "used", "used_at": now.isoformat()})
    enqueue(db, "coupon.validated", {
        "redemption_id": redemption.id, "coupon_id": redemption.coupon_id, "partner_id": partner_id,
        "user_id": redemption.tourist_id, "validated_by": actor["id"], "occurred_at": now.isoformat(),
    })
    return {"redemption_id": redemption.id, "status": "used", "used_at": now, "validated_by": actor["id"]}
