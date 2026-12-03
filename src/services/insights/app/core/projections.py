import os
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.insights.app.models.economy import CouponFact, EconomicFact, TouristDimension
from services.insights.app.models.facts import AccessLog, TouristLogin, VisitFact
from shared.internal_client import call_internal
from shared.projections import insert_once, timestamp


def profile(db: Session, payload: dict) -> None:
    user = payload["user_id"]
    insert_once(db, TouristDimension, {"user_id": user, "country": "Unknown", "interests": [], "version": -1},
                ["user_id"])
    row = db.get(TouristDimension, user, with_for_update=True)
    assert row is not None
    if payload.get("version", 0) >= row.version:
        row.country = payload.get("country_of_origin") or "Unknown"
        row.interests = sorted(set(payload.get("category_ids", [])))
        row.version = payload.get("version", 0)
        if payload.get("registered_at"):
            row.registered_at = timestamp(payload["registered_at"])
    db.flush()


def visit(db: Session, payload: dict) -> dict:
    dimension = db.get(TouristDimension, payload["user_id"])
    if dimension is None:
        if "country_of_origin" in payload:  # Existing producer snapshot contract.
            snapshot = {**payload, "category_ids": payload.get("interests", [])}
        else:
            snapshot = call_internal(os.environ.get("AUTH_SERVICE_URL", "http://auth:8001"), "GET",
                                     f"/internal/users/{payload['user_id']}")
        profile(db, snapshot)
        dimension = db.get(TouristDimension, payload["user_id"])
    assert dimension is not None
    instant = timestamp(payload["occurred_at"])
    identity = payload.get("visit_id") or str(uuid5(NAMESPACE_URL,
        f"visit:{payload['user_id']}:{payload['tourist_spot_id']}:{instant.isoformat()}"))
    inserted = insert_once(db, VisitFact, {
        "id": identity, "user_id": payload["user_id"], "tourist_spot_id": payload["tourist_spot_id"],
        "spot_name": payload.get("spot_name"), "spot_latitude": payload.get("latitude"),
        "spot_longitude": payload.get("longitude"), "country_of_origin": dimension.country,
        "interests": ",".join(dimension.interests), "occurred_at": instant,
    }, ["user_id", "tourist_spot_id", "occurred_at"])
    if not inserted:
        existing = db.scalar(select(VisitFact).where(VisitFact.user_id == payload["user_id"],
            VisitFact.tourist_spot_id == payload["tourist_spot_id"],
            VisitFact.occurred_at == instant).with_for_update())
        if existing is not None:
            identity = existing.id
            # Repair missing legacy dimensions without replacing a recorded historical location.
            for field, source in (("spot_name", "spot_name"), ("spot_latitude", "latitude"),
                                  ("spot_longitude", "longitude")):
                if getattr(existing, field) is None and payload.get(source) is not None:
                    setattr(existing, field, payload[source])
    return {"id": identity, "status": "ingested" if inserted else "already_ingested"}


def login(db: Session, payload: dict) -> None:
    instant = timestamp(payload["occurred_at"])
    identity = payload.get("event_id") or str(uuid5(NAMESPACE_URL,
        f"login:{payload['user_id']}:{instant.isoformat()}"))
    insert_once(db, TouristLogin, {"id": identity, "user_id": payload["user_id"], "occurred_at": instant}, ["id"])


def access(db: Session, payload: dict) -> None:
    """Registro de acesso à aplicação (RF07): evento `access.registered`."""
    db.add(AccessLog(user_id=payload["user_id"], client=payload.get("client")))


def credit(db: Session, payload: dict) -> None:
    economic(db, payload, payload["ledger_id"], 1)


def debit(db: Session, payload: dict) -> None:
    economic(db, payload, "redemption:" + payload["redemption_id"], -1)


def economic(db: Session, payload: dict, identity: str, sign: int) -> None:
    amount = int(payload["amount"])
    if amount <= 0:
        raise ValueError("Economic event amount must be positive")
    insert_once(db, EconomicFact, {"id": identity, "user_id": payload["user_id"], "amount": sign * amount,
                                  "occurred_at": timestamp(payload["occurred_at"])}, ["id"])


def coupon_redeemed(db: Session, payload: dict) -> None:
    coupon(db, payload, "redeemed_at")


def coupon_validated(db: Session, payload: dict) -> None:
    coupon(db, payload, "validated_at")


def coupon(db: Session, payload: dict, field: str) -> None:
    identity = payload["redemption_id"]
    insert_once(db, CouponFact, {"redemption_id": identity}, ["redemption_id"])
    row = db.scalar(select(CouponFact).where(CouponFact.redemption_id == identity).with_for_update())
    if getattr(row, field) is None:
        setattr(row, field, timestamp(payload["occurred_at"]))
