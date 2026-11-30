import hashlib
import os
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from services.notifications.app.core.deps import get_db
from services.notifications.app.core.preferences import lock_preferences
from services.notifications.app.core.provider import cipher
from services.notifications.app.models.push import Device, Preference, PushAudit, PushDelivery
from shared.audit import record_audit
from shared.errors import ApiError
from shared.projections import insert_once
from shared.rbac import require_role

router = APIRouter(tags=["push"])
tourist = require_role("tourist")
admin = require_role("admin")


class PreferencesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class DeviceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: SecretStr = Field(min_length=1, max_length=4096)


@router.get("/notification-preferences")
def preferences(claims: dict = Depends(tourist), db: Session = Depends(get_db)) -> dict:
    row = db.get(Preference, claims["sub"])
    return {"enabled": row.enabled if row else True}


@router.put("/notification-preferences")
def update_preferences(payload: PreferencesInput, claims: dict = Depends(tourist),
                       db: Session = Depends(get_db)) -> dict:
    row = lock_preferences(db, claims["sub"])
    row.enabled = payload.enabled
    if not row.enabled:
        db.query(PushDelivery).filter(PushDelivery.user_id == row.user_id,
            PushDelivery.status.in_(["pending", "retry"])).update({"status": "skipped", "last_error": "opt_out"})
    db.commit()
    return {"enabled": row.enabled}


@router.post("/devices", status_code=201)
def register_device(payload: DeviceInput, claims: dict = Depends(tourist), db: Session = Depends(get_db)) -> dict:
    lock_preferences(db, claims["sub"])
    token = payload.token.get_secret_value()
    hashed = hashlib.sha256(token.encode()).hexdigest()
    now = datetime.now(UTC)
    encrypted = cipher().encrypt(token.encode()).decode()
    insert_once(db, Device, {"id": str(uuid4()), "user_id": claims["sub"], "token_hash": hashed,
                "token_encrypted": encrypted, "active": True, "updated_at": now}, ["token_hash"])
    device = db.scalar(select(Device).where(Device.token_hash == hashed).with_for_update())
    assert device is not None
    if device.user_id != claims["sub"] and device.active:
        raise ApiError("device_in_use", "Remova o dispositivo da conta anterior antes de registrar.", 409)
    device.user_id, device.active, device.updated_at = claims["sub"], True, now
    device.token_encrypted = encrypted
    db.commit()
    return {"id": device.id, "active": True, "updated_at": now}


@router.get("/devices")
def devices(claims: dict = Depends(tourist), db: Session = Depends(get_db)) -> dict:
    return {"items": [{"id": row.id, "active": row.active, "updated_at": row.updated_at}
                      for row in db.scalars(select(Device).where(Device.user_id == claims["sub"]))]}


@router.delete("/devices/{device_id}", status_code=204)
def remove_device(device_id: str, claims: dict = Depends(tourist), db: Session = Depends(get_db)) -> None:
    lock_preferences(db, claims["sub"])
    device = db.get(Device, device_id, with_for_update=True)
    if device is None or device.user_id != claims["sub"]:
        raise ApiError("not_found", "Dispositivo não encontrado.", 404)
    device.active, device.token_encrypted = False, ""
    db.commit()


@router.get("/admin/push/status", dependencies=[Depends(admin)])
def status(db: Session = Depends(get_db)) -> dict:
    counts = dict(db.execute(select(PushDelivery.status, func.count()).group_by(PushDelivery.status)).all())
    return {"provider": os.environ.get("PUSH_PROVIDER", "disabled"), "deliveries": counts}


@router.get("/admin/push/dead-letters", dependencies=[Depends(admin)])
def dead_letters(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(PushDelivery).where(PushDelivery.status == "dead")
                      .order_by(PushDelivery.available_at, PushDelivery.id).limit(limit))
    return {"items": [{"id": row.id, "notification_id": row.notification_id, "attempts": row.attempts,
                       "last_error": row.last_error} for row in rows]}


@router.post("/admin/push/dead-letters/{delivery_id}/retry")
def retry(delivery_id: str, claims: dict = Depends(admin), db: Session = Depends(get_db)) -> dict:
    user = db.scalar(select(PushDelivery.user_id).where(PushDelivery.id == delivery_id))
    if user is None:
        raise ApiError("not_found", "Entrega não encontrada.", 404)
    lock_preferences(db, user)
    row = db.get(PushDelivery, delivery_id, with_for_update=True)
    assert row is not None
    if row.status != "dead":
        raise ApiError("not_dead_letter", "Entrega não está na fila de falhas.", 409)
    record_audit(db, PushAudit, actor_id=claims["sub"], action="retry_push", entity="push_deliveries",
                 entity_id=row.id, payload={"previous_attempts": row.attempts, "reason": row.last_error})
    row.status, row.attempts, row.available_at = "pending", 0, datetime.now(UTC)
    db.commit()
    return {"id": row.id, "status": row.status}
