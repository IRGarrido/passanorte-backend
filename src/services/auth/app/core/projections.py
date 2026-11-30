from datetime import datetime

from sqlalchemy.orm import Session

from services.auth.app.models.user import TouristInterest, TouristProfile, User
from shared.messaging import enqueue


def tourist_snapshot(db: Session, user: User) -> dict:
    profile = db.get(TouristProfile, user.id)
    return {"user_id": user.id, "country_of_origin": user.country_of_origin,
            "category_ids": sorted(row.category_id for row in db.query(TouristInterest)
                                   .filter(TouristInterest.user_id == user.id)),
            "version": profile.interests_version if profile else 0,
            "registered_at": profile.consent_at.isoformat()
            if profile and isinstance(profile.consent_at, datetime) else None,
            "is_active": user.is_active}


def publish_tourist(db: Session, user: User) -> None:
    db.flush()
    enqueue(db, "tourist.profile.changed", tourist_snapshot(db, user))
