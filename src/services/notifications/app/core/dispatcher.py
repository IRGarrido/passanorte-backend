import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.notifications.app.core.preferences import lock_preferences, sync_profile
from services.notifications.app.models.notification import Notification, NotificationSubscription
from services.notifications.app.models.push import Device, PushDelivery
from shared.errors import ApiError
from shared.internal_client import call_internal
from shared.projections import insert_once

KINDS = ("new_event", "new_spot", "new_route", "route_completed")


def audience(categories: list[str]) -> list[dict]:
    # Read current Auth state so content does not race an interest event in another queue.
    users, after = [], ""
    while True:
        page = call_internal(os.environ.get("AUTH_SERVICE_URL", "http://auth:8001"), "POST",
                             "/internal/notification-audience", json=categories, params={"after": after})
        users.extend(page["items"])
        if not page["next"]:
            return users
        after = page["next"]


def apply_dispatch(db: Session, payload: dict) -> dict:
    kind = payload["kind"]
    if kind not in KINDS:
        raise ApiError("invalid_kind", "Tipo de notificação inválido.", 422)
    categories = payload.get("category_ids") or ([payload["category_id"]] if payload.get("category_id") else [])
    if kind == "route_completed":
        targets = sorted(set(payload.get("user_ids", [])))
    else:
        snapshots = audience(categories)
        for snapshot in sorted(snapshots, key=lambda row: row["user_id"]):
            sync_profile(db, snapshot)
        targets = sorted({snapshot["user_id"] for snapshot in snapshots})
    now = datetime.now(UTC)
    notified = 0
    for user in targets:
        preference = lock_preferences(db, user)
        if not preference.enabled or not preference.active:
            continue
        if kind != "route_completed" and not db.scalar(select(NotificationSubscription.id).where(
            NotificationSubscription.user_id == user, NotificationSubscription.category_id.in_(categories))):
            continue
        identity = str(uuid4())
        if not insert_once(db, Notification, {
            "id": identity, "user_id": user, "kind": kind, "source_id": payload["source_id"],
            "title": payload["title"][:255], "body": (payload.get("body") or "")[:2000],
            "category_id": categories[0] if categories else None, "source_categories": categories,
            "payload_json": json.dumps(payload.get("payload"), ensure_ascii=False), "created_at": now,
        }, ["user_id", "kind", "source_id"]):
            continue
        notified += 1
        devices = db.scalars(select(Device).where(Device.user_id == user, Device.active.is_(True),
                            Device.updated_at >= now - timedelta(days=90)))
        for device in devices:
            db.add(PushDelivery(notification_id=identity, device_id=device.id, user_id=user,
                                available_at=now))
    db.flush()
    return {"notified": notified}
