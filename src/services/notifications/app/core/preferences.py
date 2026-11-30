from sqlalchemy.orm import Session

from services.notifications.app.models.notification import NotificationSubscription
from services.notifications.app.models.push import Preference
from shared.projections import insert_once


def lock_preferences(db: Session, user: str) -> Preference:
    insert_once(db, Preference, {"user_id": user, "enabled": True, "active": True, "interests_version": -1},
                ["user_id"])
    row = db.get(Preference, user, with_for_update=True)
    assert row is not None
    return row


def sync_profile(db: Session, payload: dict) -> None:
    row = lock_preferences(db, payload["user_id"])
    if payload["version"] <= row.interests_version:
        return
    row.interests_version = payload["version"]
    row.active = payload.get("is_active", True)
    db.query(NotificationSubscription).filter(NotificationSubscription.user_id == row.user_id).delete()
    db.add_all(NotificationSubscription(user_id=row.user_id, category_id=category)
               for category in sorted(set(payload.get("category_ids", []))))
    db.flush()
