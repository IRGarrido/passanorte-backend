"""Run through stdin in each owner container: python - auth|benefits|gamification|insights.

Re-emits durable source facts with their original IDs/times; no cross-schema SQL.
"""
import os
import sys

from sqlalchemy import select

from shared.db import service_session_factory
from shared.internal_client import call_internal
from shared.messaging import configure, enqueue
from shared.settings import secret


def main():
    domain = sys.argv[1]
    if domain not in {"auth", "benefits", "gamification", "insights"}:
        raise ValueError("Unknown source")
    configure(secret("RABBITMQ_URL"), domain)
    with service_session_factory().begin() as db:
        if domain == "auth":
            from services.auth.app.core.projections import publish_tourist
            from services.auth.app.models.access import TouristAccess
            from services.auth.app.models.user import User, UserRole
            for user in db.scalars(select(User).where(User.role == UserRole.tourist)):
                publish_tourist(db, user)
            for access in db.scalars(select(TouristAccess)):
                enqueue(db, "tourist.login", {"event_id": access.id, "user_id": access.user_id,
                                              "occurred_at": access.occurred_at.isoformat()})
        elif domain == "benefits":
            from services.benefits.app.models import LedgerEntry, Redemption
            for entry in db.scalars(select(LedgerEntry)):
                if entry.amount > 0:
                    enqueue(db, "guarana.credited", {"ledger_id": entry.id, "user_id": entry.tourist_id,
                            "amount": entry.amount, "occurred_at": entry.occurred_at.isoformat()})
                else:
                    enqueue(db, "guarana.debited", {"redemption_id": entry.source_id, "user_id": entry.tourist_id,
                            "amount": -entry.amount, "occurred_at": entry.occurred_at.isoformat()})
            for row in db.scalars(select(Redemption)):
                for kind, moment in (("redeemed", row.issued_at), ("validated", row.used_at)):
                    if moment:
                        enqueue(db, "coupon." + kind, {"redemption_id": row.id, "occurred_at": moment.isoformat()})
        elif domain == "gamification":
            from services.validation.app.models.visit import Visit
            for row in db.scalars(select(Visit).where(Visit.status == "validated")):
                spot = call_internal(os.environ["CATALOG_SERVICE_URL"], "GET",
                                     f"/internal/tourist-spots/{row.tourist_spot_id}")
                enqueue(db, "visit.validated", {"visit_id": row.id, "user_id": row.user_id,
                    "tourist_spot_id": row.tourist_spot_id, "occurred_at": row.occurred_at.isoformat(),
                    "spot_name": spot["name"], "latitude": spot["latitude"], "longitude": spot["longitude"]})
        else:
            from services.insights.app.core.projections import profile
            from services.insights.app.models.facts import VisitFact
            for user in db.scalars(select(VisitFact.user_id).distinct()):
                snapshot = call_internal(os.environ["AUTH_SERVICE_URL"], "GET", f"/internal/users/{user}")
                profile(db, snapshot)
    print(f"S6 {domain}: source projection replay committed.")


if __name__ == "__main__":
    main()
