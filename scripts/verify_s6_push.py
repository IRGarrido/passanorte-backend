"""PostgreSQL delivery concurrency/crash probe with a simulated provider, run in notifications."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import select

from services.notifications.app.core.preferences import lock_preferences
from services.notifications.app.core.provider import PushResult, cipher
from services.notifications.app.core.push_worker import deliver_one
from services.notifications.app.models.notification import Notification
from services.notifications.app.models.push import Device, PushDelivery
from shared.db import service_session_factory


def main():
    factory, user = service_session_factory(), str(uuid4())
    now = datetime.now(UTC)
    with factory.begin() as db:
        lock_preferences(db, user)
        device = Device(user_id=user, token_hash=uuid4().hex, token_encrypted=cipher().encrypt(b"probe").decode(),
                        updated_at=now, active=True)
        notification = Notification(user_id=user, kind="route_completed", source_id=str(uuid4()), title="S6 probe",
                                    source_categories=[])
        db.add_all([device, notification])
        db.flush()
        db.add(PushDelivery(user_id=user, device_id=device.id, notification_id=notification.id, available_at=now))
    calls = []

    def send(token, notification):
        assert token == "probe"
        calls.append(notification.id)
        return PushResult("sent", message_id="simulated-provider")

    provider = SimpleNamespace(send=send)
    with patch("services.notifications.app.core.push_worker.current_profile", return_value={
        "user_id": user, "version": 0, "category_ids": [], "is_active": True,
    }):
        def run(_):
            with factory.begin() as db:
                return deliver_one(db, provider, user_id=user)

        with ThreadPoolExecutor(max_workers=20) as pool:
            assert sum(pool.map(run, range(20))) == 1
        assert len(calls) == 1
        # Emulate external acceptance followed by a local crash before commit.
        with factory.begin() as db:
            row = db.scalar(select(PushDelivery).where(PushDelivery.user_id == user))
            row.status, row.available_at = "pending", now - timedelta(seconds=1)
        try:
            with factory.begin() as db:
                assert deliver_one(db, provider, user_id=user)
                raise RuntimeError("crash after provider accepted")
        except RuntimeError:
            pass
        assert run(0)
        assert len(calls) == 3 and len(set(calls)) == 1
    print("S6 PostgreSQL: 20 workers, one claim; crash replay retains notification ID for client deduplication.")
    print("Provider simulated; this does not prove real FCM submission.")


if __name__ == "__main__":
    main()
