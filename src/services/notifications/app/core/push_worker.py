import asyncio
import logging
import os
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from services.notifications.app.core.preferences import lock_preferences, sync_profile
from services.notifications.app.core.provider import FCM, PushResult, cipher, configured_provider
from services.notifications.app.models.notification import Notification, NotificationSubscription
from services.notifications.app.models.push import Device, PushDelivery
from shared.db import service_session_factory
from shared.internal_client import call_internal
from shared.logging import log_event
from shared.projections import timestamp

logger = logging.getLogger("push")


def current_profile(user_id: str) -> dict:
    return call_internal(os.environ.get("AUTH_SERVICE_URL", "http://auth:8001"), "GET",
                         f"/internal/users/{user_id}")


def deliver_one(db: Session, provider: FCM, *, user_id: str | None = None) -> bool:
    now = datetime.now(UTC)
    candidate = db.execute(select(PushDelivery.id, PushDelivery.user_id).where(
        PushDelivery.status.in_(["pending", "retry"]), PushDelivery.available_at <= now,
        *([PushDelivery.user_id == user_id] if user_id else []),
    ).order_by(PushDelivery.available_at, PushDelivery.id).limit(1)).first()
    if candidate is None:
        return False
    snapshot = current_profile(candidate.user_id)
    sync_profile(db, snapshot)
    preference = lock_preferences(db, candidate.user_id)
    delivery = db.scalar(select(PushDelivery).where(PushDelivery.id == candidate.id)
                         .with_for_update(skip_locked=True).execution_options(populate_existing=True))
    if delivery is None or delivery.status not in {"pending", "retry"} or timestamp(delivery.available_at) > now:
        return False
    device = db.get(Device, delivery.device_id, with_for_update=True)
    notification = db.get(Notification, delivery.notification_id)
    assert device is not None and notification is not None
    interested = notification.kind == "route_completed" or db.scalar(select(NotificationSubscription.id).where(
        NotificationSubscription.user_id == delivery.user_id,
        NotificationSubscription.category_id.in_(notification.source_categories))) is not None
    if (not preference.enabled or not preference.active or not interested or not device.active
            or not snapshot.get("is_active", False)
            or device.user_id != delivery.user_id or timestamp(device.updated_at) < now - timedelta(days=90)):
        delivery.status, delivery.last_error = "skipped", "not_eligible"
        return True
    delivery.attempts += 1
    try:
        result = provider.send(cipher().decrypt(device.token_encrypted.encode()).decode(), notification)
    except Exception:  # Preserve durable retry; never log token, credential or provider response body.
        result = PushResult("retry", "provider_unavailable")
    delivery.last_error = result.error
    if result.status == "sent":
        delivery.status, delivery.sent_at = "sent", now
        delivery.provider_message_id = result.message_id
    elif result.status == "invalid_token":
        delivery.status, device.active = "dead", False
        device.token_encrypted = ""
    elif result.status == "dead" or delivery.attempts >= 5:
        delivery.status = "dead"
    else:
        delivery.status = "retry"
        delivery.available_at = now + timedelta(seconds=max(result.retry_after, 60 * 2 ** (delivery.attempts - 1)))
    log_event(logger, "push_attempt", notification_id=notification.id, delivery_id=delivery.id,
              status=delivery.status, attempts=delivery.attempts, error=delivery.last_error)
    return True


def worker_factory():
    provider = configured_provider()

    def tick():
        with service_session_factory().begin() as db:
            db.query(Device).filter(Device.updated_at < datetime.now(UTC) - timedelta(days=90),
                                    Device.token_encrypted != "").update({"active": False, "token_encrypted": ""})
            if provider is not None:
                deliver_one(db, provider)

    async def run():
        while True:
            try:
                await asyncio.to_thread(tick)
            except Exception as exc:
                log_event(logger, "push_worker_error", error=type(exc).__name__)
            await asyncio.sleep(0.25)
    return run()
