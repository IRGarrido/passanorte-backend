from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from services.insights.app.api.periods import period_range
from services.insights.app.core.deps import get_db, require_role
from services.insights.app.models.economy import EconomicFact, TouristDimension
from services.insights.app.models.facts import TouristLogin, VisitFact

router = APIRouter(tags=["dashboard"], dependencies=[Depends(require_role("admin"))])
Period = tuple[datetime, datetime]


def within(column, period):
    return (column >= period[0], column < period[1])


@router.get("/dashboard/summary")
def summary(period: Period = Depends(period_range), db: Session = Depends(get_db)) -> dict:
    def count(model, column):
        return select(func.count()).select_from(model).where(*within(column, period)).scalar_subquery()
    economic = select(
        func.coalesce(func.sum(case((EconomicFact.amount > 0, EconomicFact.amount), else_=0)), 0).label("credit"),
        func.coalesce(func.sum(case((EconomicFact.amount < 0, -EconomicFact.amount), else_=0)), 0).label("debit"),
    ).where(*within(EconomicFact.occurred_at, period)).subquery()
    # One MVCC snapshot for all totals, with one database round trip per request.
    row = db.execute(select(
        count(TouristDimension, TouristDimension.registered_at).label("registered_tourists"),
        count(TouristLogin, TouristLogin.occurred_at).label("tourist_logins"),
        count(VisitFact, VisitFact.occurred_at).label("validated_visits"),
        economic.c.credit.label("guarana_credited"), economic.c.debit.label("guarana_spent"),
    )).mappings().one()
    return {"from": period[0], "to": period[1], **row}


@router.get("/accesses")
def accesses(period: Period = Depends(period_range), db: Session = Depends(get_db)) -> dict:
    total = db.scalar(select(func.count()).select_from(TouristLogin).where(*within(TouristLogin.occurred_at, period)))
    return {"total": total, "by_period": [{"start": period[0], "end": period[1], "count": total,
                                           "tourist_logins": total}]}


@router.get("/heatmap")
def heatmap(period: Period = Depends(period_range), db: Session = Depends(get_db)) -> dict:
    rows = db.execute(select(VisitFact.tourist_spot_id, func.max(VisitFact.spot_name),
        func.max(VisitFact.spot_latitude), func.max(VisitFact.spot_longitude), func.count())
        .where(*within(VisitFact.occurred_at, period), VisitFact.spot_latitude.is_not(None),
               VisitFact.spot_longitude.is_not(None)).group_by(VisitFact.tourist_spot_id)
        .order_by(VisitFact.tourist_spot_id)).all()
    total = sum(row[4] for row in rows)
    return {"items": [{"tourist_spot_id": spot, "name": name, "lat": float(str(lat)), "lng": float(str(lng)),
                       "visit_count": count, "weight": count / total} for spot, name, lat, lng, count in rows],
            "total": len(rows), "map_provider": "OpenStreetMap", "attribution": "© OpenStreetMap contributors"}


@router.get("/rankings/tourist-spots")
def ranking(period: Period = Depends(period_range), segment: str | None = Query(None, pattern="^(day|month|year)$"),
            db: Session = Depends(get_db)) -> dict:
    if segment:
        period = period_range(segment, None, None)
    rows = db.execute(select(VisitFact.tourist_spot_id, func.count()).where(*within(VisitFact.occurred_at, period))
        .group_by(VisitFact.tourist_spot_id).order_by(func.count().desc(), VisitFact.tourist_spot_id)).all()
    return {"items": [{"tourist_spot_id": spot, "visit_count": count} for spot, count in rows]}


def tourists(db: Session, period: Period):
    visited = select(VisitFact.user_id).where(*within(VisitFact.occurred_at, period)).distinct()
    return db.scalars(select(TouristDimension).where(TouristDimension.user_id.in_(visited))).all()


@router.get("/distributions/country-of-origin")
def country_distribution(period: Period = Depends(period_range), db: Session = Depends(get_db)) -> dict:
    people = tourists(db, period)
    counts: dict[str, int] = {}
    for person in people:
        counts[person.country] = counts.get(person.country, 0) + 1
    return {"items": [{"country_of_origin": key, "count": count, "share": count / len(people)}
                      for key, count in sorted(counts.items())], "total": len(counts), "tourists": len(people)}


@router.get("/distributions/interests")
def interests_distribution(period: Period = Depends(period_range), db: Session = Depends(get_db)) -> dict:
    people = tourists(db, period)
    counts: dict[str, int] = {}
    for person in people:
        for category in set(person.interests):
            counts[category] = counts.get(category, 0) + 1
    return {"items": [{"interest": key, "count": count, "share": count / len(people)}
                      for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))],
            "total": len(counts), "tourists": len(people), "multiple_selection": True}
