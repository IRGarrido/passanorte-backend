"""Adaptador do painel web para os agregados (SPE-07, RF06–RF10).

Superfície ``/api/v1/dashboard/*`` no formato do painel (camelCase, ids
numéricos, datas ISO e percentuais 0–100) sobre os MESMOS fatos locais,
sem alterar os endpoints públicos ``/heatmap`` ``/accesses``
``/rankings/tourist-spots`` ``/distributions/*``.

Consultas nunca saem do banco do serviço (Princípio I) e não há cache
distribuído (Princípio VII). Todos os endpoints são admin (RF03).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, SupportsFloat, cast

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from services.insights.app.core.deps import get_db, require_role
from services.insights.app.models.facts import AccessLog, TouristLogin, VisitFact
from shared.panel_contracts import (
    numeric_id,
    panel_request_error,
)

router = APIRouter(tags=["panel-dashboard"])
require_admin = require_role("admin")

def _window(startDate: str, endDate: str) -> tuple[datetime, datetime]:
    """Janela [início do dia inicial, início do dia após o final) —
    datas ISO do painel; fim exclusivo."""
    try:
        start = datetime.fromisoformat(f"{startDate}T00:00:00+00:00")
        end = datetime.fromisoformat(f"{endDate}T00:00:00+00:00") + timedelta(days=1)
    except (ValueError, TypeError):
        raise panel_request_error("Datas devem ser ISO (YYYY-MM-DD).") from None
    if end <= start:
        raise panel_request_error("A janela do período é inválida.")
    return start, end


def _parse_date(value: str) -> datetime:
    try:
        return datetime.fromisoformat(f"{value}T00:00:00+00:00")
    except (ValueError, TypeError):
        raise panel_request_error("A data de referência deve ser ISO (YYYY-MM-DD).") from None


def _range_for(granularity: str, reference: datetime) -> tuple[datetime, datetime]:
    if granularity == "day":
        return reference, reference + timedelta(days=1)
    if granularity == "month":
        start = reference.replace(day=1)
        end = (start.replace(year=start.year + 1, month=1, day=1) if start.month == 12
               else start.replace(month=start.month + 1, day=1))
        return start, end
    start = reference.replace(month=1, day=1)
    return start, start.replace(year=start.year + 1, month=1, day=1)


# --- heatmap (RF06) ----------------------------------------------------------------

@router.get("/dashboard/heatmap", dependencies=[Depends(require_admin)])
def panel_heatmap(
    groupBy: str = Query(default="spot", pattern="^(spot|region)$"),
    startDate: str = Query(...),
    endDate: str = Query(...),
    db: Session = Depends(get_db),
) -> dict:
    if groupBy not in ("spot", "region"):
        raise panel_request_error("groupBy deve ser spot ou region.")
    start, end = _window(startDate, endDate)
    markers: list[dict[str, Any]] = []
    if groupBy == "spot":
        rows = (
            db.query(
                VisitFact.tourist_spot_id,
                func.max(VisitFact.spot_name),
                func.max(VisitFact.spot_latitude),
                func.max(VisitFact.spot_longitude),
                func.count(VisitFact.id),
            )
            .filter(VisitFact.occurred_at >= start, VisitFact.occurred_at < end)
        ).group_by(VisitFact.tourist_spot_id).all()
        for spot_id, name, lat, lng, weight in rows:
            if name is None or lat is None or lng is None:
                continue  # snapshot incompleto do fato — fora da superfície do mapa
            markers.append({
                "spotId": numeric_id(str(spot_id)),
                "name": name,
                "latitude": float(cast(SupportsFloat, lat)),
                "longitude": float(cast(SupportsFloat, lng)),
                "weight": int(weight),
            })
    else:
        rows = (
            db.query(
                VisitFact.region_hint,
                func.avg(VisitFact.spot_latitude),
                func.avg(VisitFact.spot_longitude),
                func.count(VisitFact.id),
            )
            .filter(VisitFact.occurred_at >= start, VisitFact.occurred_at < end,
                    VisitFact.region_hint.is_not(None), VisitFact.region_hint != "")
            .group_by(VisitFact.region_hint)
        ).all()
        for region, lat, lng, weight in rows:
            if lat is None or lng is None:
                # região sem coordenadas de referência: usa o centro "0" da região
                lat, lng = 0.0, 0.0
            markers.append({
                "spotId": None,
                "name": region,
                "latitude": float(cast(SupportsFloat, lat)),
                "longitude": float(cast(SupportsFloat, lng)),
                "weight": int(weight),
            })
    markers.sort(key=lambda marker: -marker["weight"])
    return {"markers": markers}


# --- access-counts (RF07) ----------------------------------------------------------

@router.get("/dashboard/access-counts", dependencies=[Depends(require_admin)])
def panel_access_counts(
    period: str = Query(..., pattern="^(today|week|month|custom)$"),
    startDate: str | None = None,
    endDate: str | None = None,
    db: Session = Depends(get_db),
) -> dict:
    if period == "custom":
        if not startDate or not endDate:
            raise panel_request_error("Período custom exige startDate e endDate.")
        start, end = _window(startDate, endDate)
    else:
        now = datetime.now(UTC)
        if period == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "week":
            start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1) if period == "today" else now + timedelta(days=1)

    daily_rows = (
        db.query(
            func.date(AccessLog.occurred_at),
            func.count(AccessLog.id),
            func.count(func.distinct(AccessLog.user_id)),
        )
        .filter(AccessLog.occurred_at >= start, AccessLog.occurred_at < end)
        .group_by(func.date(AccessLog.occurred_at))
        .all()
    )
    login_rows = (
        db.query(
            func.date(TouristLogin.occurred_at),
            func.count(TouristLogin.id),
        )
        .filter(TouristLogin.occurred_at >= start, TouristLogin.occurred_at < end)
        .group_by(func.date(TouristLogin.occurred_at))
        .all()
    )
    logins_by_day = {str(date): int(count) for date, count in login_rows}
    daily: list[dict[str, Any]] = []
    for day, events, unique in daily_rows:
        day = str(day)
        events = int(events) + logins_by_day.get(day, 0)
        tourists = int(unique) or logins_by_day.get(day, 0)
        daily.append({"date": day, "uniqueTourists": tourists, "accessEvents": events})
    daily.sort(key=lambda row: row["date"])
    daily = [row for row in daily if row["accessEvents"] > 0]  # dias COM eventos
    return {
        "period": period,
        "uniqueTouristDays": len(daily),
        "totalAccessEvents": sum(row["accessEvents"] for row in daily),
        "daily": daily,
    }


# --- spot-ranking (RF08) ------------------------------------------------------------

def _rank_rows(db: Session, granularity: str, reference_date: str, limit: int) -> list[dict]:
    reference = _parse_date(reference_date)
    start, end = _range_for(granularity, reference)
    rows = (
        db.query(
            VisitFact.tourist_spot_id,
            func.max(VisitFact.spot_name),
            func.count(VisitFact.id),
        )
        .filter(VisitFact.occurred_at >= start, VisitFact.occurred_at < end)
        .group_by(VisitFact.tourist_spot_id)
        .order_by(func.count(VisitFact.id).desc(), VisitFact.tourist_spot_id)
        .all()
    )
    items = []
    position = 0
    for spot_id, name, visits in rows:
        if name is None or int(visits) < 1:
            continue
        position += 1
        items.append({
            "position": position,
            "spotId": numeric_id(str(spot_id)),
            "name": name,
            "visits": int(visits),
        })
        if position >= limit:
            break
    return items


@router.get("/dashboard/spot-ranking", dependencies=[Depends(require_admin)])
def panel_spot_ranking(
    granularity: str = Query(..., pattern="^(day|month|year)$"),
    referenceDate: str = Query(...),
    limit: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict:
    return {
        "granularity": granularity,
        "referenceDate": referenceDate,
        "items": _rank_rows(db, granularity, referenceDate, limit),
    }


# --- visitor-countries (RF09) -------------------------------------------------------

@router.get("/dashboard/visitor-countries", dependencies=[Depends(require_admin)])
def panel_visitor_countries(
    startDate: str = Query(...),
    endDate: str = Query(...),
    db: Session = Depends(get_db),
) -> dict:
    start, end = _window(startDate, endDate)
    country_filter = (VisitFact.country_of_origin.is_not(None), VisitFact.country_of_origin != "")
    total_visitors = (
        db.query(func.count(func.distinct(VisitFact.user_id)))
        .filter(VisitFact.occurred_at >= start, VisitFact.occurred_at < end, *country_filter)
        .scalar()
    )
    rows = (
        db.query(
            VisitFact.country_of_origin,
            func.count(func.distinct(VisitFact.user_id)),
        )
        .filter(VisitFact.occurred_at >= start, VisitFact.occurred_at < end,
                VisitFact.country_of_origin.is_not(None), VisitFact.country_of_origin != "")
        .group_by(VisitFact.country_of_origin)
        .order_by(func.count(func.distinct(VisitFact.user_id)).desc(), VisitFact.country_of_origin)
        .all()
    )
    total = int(total_visitors or 0)
    items = [
        {
            "country": country,
            "tourists": int(tourists),
            "share": round(100 * int(tourists) / total, 2) if total else 0.0,
        }
        for country, tourists in rows
    ]
    return {"totalVisitors": total, "items": items}


# --- visitor-interests (RF10) -------------------------------------------------------

@router.get("/dashboard/visitor-interests", dependencies=[Depends(require_admin)])
def panel_visitor_interests(
    startDate: str = Query(...),
    endDate: str = Query(...),
    db: Session = Depends(get_db),
) -> dict:
    start, end = _window(startDate, endDate)
    facts = db.query(VisitFact.user_id, VisitFact.interests).filter(
        VisitFact.occurred_at >= start, VisitFact.occurred_at < end,
        VisitFact.interests.is_not(None), VisitFact.interests != "",
    ).all()
    per_user: dict[str, set[str]] = {}
    for user_id, interests_csv in facts:
        tokens = {token for token in str(interests_csv).split(",") if token}
        per_user.setdefault(str(user_id), set()).update(tokens)
    counts: dict[str, int] = {}
    for tokens in per_user.values():
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
    total_selections = sum(len(tokens) for tokens in per_user.values())
    items = [
        {
            "interestKey": key,
            "interestLabel": key,
            "tourists": count,
            "share": round(100 * count / total_selections, 2) if total_selections else 0.0,
        }
        for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    return {
        "totalVisitors": len(per_user),
        "totalSelections": total_selections,
        "items": items,
    }
