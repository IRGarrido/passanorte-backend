"""Adaptador do painel web para o catálogo (SPE-03/04/05).

Pontos de divergência entre o contrato do painel (probe 2026-11) e a API
pública deste serviço, resolvidos AQUI sem alterar os endpoints públicos:

- ``camelCase`` e ids numéricos estáveis (``shared.panel_contracts``);
- ``GET /tourist-spots`` com paginação ``page/pageSize`` e categorias como
  chaves do catálogo (casefold do nome) quando o chamador é operador do
  painel (admin/employee) — ver ``panel_spot_list_payload``;
- eventos com ``occurrenceDate`` (date) como único vínculo temporal;
- rotas de turismo do painel em ``/gamification/routes`` com brinde (prize)
  embutido — o estoque vive no serviço gamification (HTTP interno).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from services.catalog.app.api.routes import route_changed
from services.catalog.app.api.spots import _spot_query
from services.catalog.app.api.spots_admin import _validate_schedule
from services.catalog.app.core.deps import get_db, require_role
from services.catalog.app.models.audit import AuditLog
from services.catalog.app.models.route import Route, RoutePoint
from services.catalog.app.models.spot import (
    Category,
    Event,
    OpeningSchedule,
    SpotCategory,
    SpotStatus,
    TouristSpot,
)
from shared.audit import record_audit
from shared.internal_client import call_internal
from shared.panel_contracts import (
    iso_or_none,
    numeric_id,
    panel_not_found,
    panel_request_error,
)

router = APIRouter(tags=["panel"])
internal_router = APIRouter(tags=["internal"])
require_admin = require_role("admin")

# Vocabulário de dias da semana do painel (chaves do contrato) →
# day_of_week do banco (0 = domingo … 6 = sábado).
_WEEKDAY_TO_DAY = {"sunday": 0, "monday": 1, "tuesday": 2, "wednesday": 3,
                   "thursday": 4, "friday": 5, "saturday": 6}
_DAY_TO_WEEKDAY = {day: key for key, day in _WEEKDAY_TO_DAY.items()}

_STATUS_BY_CAMEL = {
    "open": SpotStatus.open,
    "temporarilyClosed": SpotStatus.temporarily_closed,
    "permanentlyClosed": SpotStatus.permanently_closed,
}

# Superfície do painel (enum fechado do contrato SpotView, camelCase):
_STATUS_TO_CAMEL = {
    SpotStatus.open.value: "open",
    SpotStatus.temporarily_closed.value: "temporarilyClosed",
    SpotStatus.permanently_closed.value: "permanentlyClosed",
}


def gamification_caller() -> Callable[..., dict]:
    base = os.environ.get("GAMIFICATION_SERVICE_URL", "http://gamification:8004")

    def call(method: str, path: str, *, missing_ok: bool = False, body: dict | None = None) -> dict:
        return call_internal(base, method, path, missing_ok=missing_ok, json=body)

    return call


def get_prize_caller() -> Callable[..., dict]:
    """Dependência injetável da consulta de brindes (testes sobrescrevem)."""
    return gamification_caller()


# --- chaves de categoria (interesses do turista e temas do ponto) ---------------


# --- chaves de categoria (interesses do turista e temas do ponto) ---------------

@internal_router.get("/internal/categories")
def internal_categories(db: Session = Depends(get_db)) -> list[dict]:
    """Catálogo de categorias no formato do painel: key = casefold do nome."""
    cats = db.query(Category).filter(Category.is_active.is_(True)).order_by(Category.name).all()
    return [{"key": category.name.casefold(), "label": category.name} for category in cats]


@internal_router.get("/internal/tourist-spots/numeric/{spot_n}")
def internal_spot_by_numeric(spot_n: int, db: Session = Depends(get_db)) -> dict:
    """Resolução numeric → snapshot interno (usado na concessão de brindes)."""
    spot = resolve_spot(db, spot_n)
    return {"id": spot.id, "numericId": spot_n, "name": spot.name, "status": spot.status.value}


def _resolve_categories(db: Session, keys: list[str]) -> list[str]:
    """Converte chaves do painel em ids de categoria validados (ativos)."""
    if not keys:
        raise panel_request_error("Selecione ao menos uma categoria ativa.")
    catalog = {category.name.casefold(): category
               for category in db.query(Category).filter(Category.is_active.is_(True)).all()}
    resolved: dict[str, str] = {}
    for key in keys:
        category = catalog.get((key or "").casefold())
        if category is None or category.name.casefold() in resolved:
            raise panel_request_error("Categoria fora do catálogo de interesses.", [key])
        resolved[category.name.casefold()] = category.id
    return list(resolved.values())


# --- pontos turísticos -----------------------------------------------------------

def resolve_spot(db: Session, spot_n: int) -> TouristSpot:
    for spot in _spot_query(db):
        if numeric_id(spot.id) == spot_n:
            return spot
    raise panel_not_found("Ponto turístico não encontrado.")


def _spot_categories(db: Session, spot_id: str) -> list[str]:
    rows = (
        db.query(Category.name)
        .join(SpotCategory, SpotCategory.category_id == Category.id)
        .filter(SpotCategory.spot_id == spot_id)
        .order_by(Category.name)
        .all()
    )
    return [name.casefold() for (name,) in rows]


def panel_spot_view(db: Session, spot: TouristSpot) -> dict:
    return {
        "id": numeric_id(spot.id),
        "name": spot.name,
        "description": spot.description,
        "latitude": float(spot.latitude),
        "longitude": float(spot.longitude),
        "toleranceRadiusM": spot.tolerance_radius_m,
        "status": _STATUS_TO_CAMEL[spot.status.value],
        "categories": _spot_categories(db, spot.id),
        "schedule": [
            {
                "weekday": _DAY_TO_WEEKDAY[row.day_of_week],
                "opensAt": row.opens_at,
                "closesAt": row.closes_at,
            }
            for row in db.query(OpeningSchedule).filter(OpeningSchedule.spot_id == spot.id)
            .order_by(OpeningSchedule.day_of_week, OpeningSchedule.opens_at)
        ],
        "createdAt": iso_or_none(spot.created_at),
        "updatedAt": iso_or_none(spot.updated_at),
    }


def panel_spot_list_payload(db: Session, spots: list[TouristSpot], *, page: int, page_size: int) -> dict:
    page_items = spots[(page - 1) * page_size: page * page_size]
    return {
        "items": [panel_spot_view(db, spot) for spot in page_items],
        "total": len(spots),
        "page": page,
        "pageSize": page_size,
    }


def resolve_status_camel(value: str) -> SpotStatus:
    status = _STATUS_BY_CAMEL.get(value)
    if status is None:
        raise panel_request_error("Status desconhecido.", [value])
    return status


def apply_schedule_entries(db: Session, spot: TouristSpot, entries: list[dict]) -> None:
    rows = []
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("weekday") not in _WEEKDAY_TO_DAY:
            raise panel_request_error("Dia da semana fora do vocabulário do contrato.")
        rows.append((_WEEKDAY_TO_DAY[entry["weekday"]], entry["opensAt"], entry["closesAt"]))
    _validate_schedule(sorted(rows))
    db.query(OpeningSchedule).filter(OpeningSchedule.spot_id == spot.id).delete()
    for day, opens, closes in sorted(rows):
        db.add(OpeningSchedule(spot_id=spot.id, day_of_week=day, opens_at=opens, closes_at=closes))


def update_timestamps(spot: TouristSpot) -> None:
    spot.updated_at = datetime.now()


# --- eventos ----------------------------------------------------------------------

def resolve_event(db: Session, event_n: int) -> Event:
    for event in db.scalars(select(Event)):
        if numeric_id(event.id) == event_n:
            return event
    raise panel_not_found("Evento não encontrado.")


def panel_event_view(event: Event) -> dict:
    """occurrenceDate é a data (YYYY-MM-DD) do instante de ocorrência."""
    occurs = event.occurs_at
    return {
        "id": numeric_id(event.id),
        "spotId": numeric_id(event.tourist_spot_id),
        "occurrenceDate": occurs.strftime("%Y-%m-%d"),
        "description": event.description,
        "ticketPrice": float(event.ticket_price),
    }


def panel_list_events(db: Session, spot_n: int | None) -> list[dict]:
    query = db.query(Event)
    if spot_n is not None:
        spot = resolve_spot(db, spot_n)
        query = query.filter(Event.tourist_spot_id == spot.id)
    events = query.order_by(Event.occurs_at, Event.id).all()
    return [panel_event_view(event) for event in events]


def occurrence_start(occurrence: str) -> datetime:
    try:
        value = date.fromisoformat(occurrence)
    except (ValueError, TypeError):
        raise panel_request_error("occurrenceDate deve ser uma data ISO (YYYY-MM-DD).") from None
    from services.catalog.app.core.discovery import event_time  # noqa: PLC0415

    return event_time(datetime.combine(value, datetime.min.time()))


# --- rotas de turismo (painel) — brinde vive no gamification -----------------------

def _route_status(route: Route) -> str:
    return "active" if (route.is_active and not route.is_removed) else "archived"


def _route_points(route: Route) -> list[RoutePoint]:
    return sorted((point for point in route.points if point.is_active), key=lambda point: point.position)


def _prize_view(prize_caller, route: Route) -> dict:
    prize = prize_caller("GET", f"/internal/prizes/{route.prize_id}", missing_ok=True)
    if prize is None:
        raise panel_not_found("Brinde da rota não encontrado.")
    return {
        "id": numeric_id(prize["id"]),
        "name": prize["name"],
        "stockQuantity": int(prize["stock_quantity"]),
    }


def _summary(route: Route, prize_caller) -> dict:
    return {
        "id": numeric_id(route.id),
        "name": route.name,
        "description": route.description or "",
        "spotCount": len(_route_points(route)),
        "prize": _prize_view(prize_caller, route),
        "status": _route_status(route),
    }


def _detail(route: Route, prize_caller) -> dict:
    return {
        "id": numeric_id(route.id),
        "name": route.name,
        "description": route.description or "",
        "spots": [
            {"spotId": numeric_id(point.tourist_spot_id), "displayOrder": point.position + 1}
            for point in _route_points(route)
        ],
        "prize": _prize_view(prize_caller, route),
        "status": _route_status(route),
    }


def _resolve_route(db: Session, route_n: int, *, excluded_active: bool = False) -> Route:
    """Resolve rota por id numérico. Com ``excluded_active``, recusa rota
    arquivada (is_removed) com 404 — PATCH/DELETE atingem apenas ativas."""
    query = select(Route).options(selectinload(Route.points))
    if excluded_active:
        query = query.where(Route.is_removed.is_(False))
    for route in db.scalars(query):
        if numeric_id(route.id) == route_n:
            return route
    raise panel_not_found("Rota ou ponto turístico não encontrado.")


def _validate_panel_points(db: Session, entries: list[dict]) -> list[str]:
    """Valida os pontos do painel; probe: ponto desconhecido/removido no
    create/edit ⇒ 404. Devolve os ids internos em ordem."""
    try:
        ordered = sorted(entries, key=lambda entry: int(entry["displayOrder"]))
        display_values = [int(entry["displayOrder"]) for entry in ordered]
        spot_n_values = [int(entry["spotId"]) for entry in ordered]
    except (TypeError, ValueError, AttributeError, KeyError):
        raise panel_request_error("Corpo de spots fora do contrato do painel.") from None
    if display_values != list(range(1, len(ordered) + 1)):
        raise panel_request_error("displayOrder deve formar a sequência 1..n sem lacunas.")
    if not spot_n_values:
        raise panel_request_error("A rota exige ao menos um ponto.")
    if len(set(spot_n_values)) != len(spot_n_values):
        raise panel_request_error("A rota não pode repetir o mesmo ponto.")
    lookup = {numeric_id(spot.id): spot.id for spot in _spot_query(db)}
    resolved = [lookup.get(spot_n) for spot_n in spot_n_values]
    if any(value is None for value in resolved):
        raise panel_not_found("Rota ou ponto turístico não encontrado.")
    return [str(value) for value in resolved]


class PanelRouteCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=2000)
    spots: list[dict] = Field(min_length=1)
    prize: dict


class PanelRouteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    spots: list[dict] | None = None


@router.get("/gamification/routes", dependencies=[Depends(require_admin)])
def panel_list_routes(
    includeArchived: bool = False, db: Session = Depends(get_db), prize_caller=Depends(get_prize_caller),
) -> dict:

    query = db.query(Route).options(selectinload(Route.points)).filter(Route.is_removed.is_(False))
    if not includeArchived:
        query = query.filter(Route.is_active.is_(True))
    routes = query.order_by(Route.name, Route.id).all()
    return {"items": [_summary(route, prize_caller) for route in routes]}


@router.get("/gamification/routes/{route_id}", dependencies=[Depends(require_admin)])
def panel_get_route(
    route_id: int, db: Session = Depends(get_db), prize_caller=Depends(get_prize_caller),
) -> dict:
    route = _resolve_route(db, route_id)
    return _detail(route, prize_caller)


@router.post("/gamification/routes", status_code=201, dependencies=[Depends(require_admin)])
def panel_create_route(
    payload: PanelRouteCreate, claims: dict = Depends(require_admin), db: Session = Depends(get_db),
    prize_caller=Depends(get_prize_caller),
) -> dict:
    points = _validate_panel_points(db, payload.spots)
    prize_name = payload.prize.get("name")
    initial_stock = payload.prize.get("initialStock")
    if (not isinstance(prize_name, str) or not 1 <= len(prize_name) <= 200
            or not isinstance(initial_stock, int) or isinstance(initial_stock, bool) or initial_stock < 0):
        raise panel_request_error("Corpo de prize fora do contrato do painel.")
    prize = prize_caller("POST", "/internal/prizes", body={"name": prize_name, "initial_stock": initial_stock})
    route = Route(
        name=payload.name, description=payload.description, prize_id=prize["id"],
        category_ids=[], reward_amount=0, is_active=True,
        points=[RoutePoint(tourist_spot_id=spot_id, position=index) for index, spot_id in enumerate(points)],
    )
    db.add(route)
    db.flush()
    record_audit(db, AuditLog, actor_id=claims["sub"], action="create_route", entity="route", entity_id=route.id)
    db.commit()
    return _detail(route, prize_caller)


@router.patch("/gamification/routes/{route_id}", dependencies=[Depends(require_admin)])
def panel_update_route(route_id: int, payload: PanelRouteUpdate, claims: dict = Depends(require_admin),
                       db: Session = Depends(get_db), prize_caller=Depends(get_prize_caller)) -> dict:
    route = _resolve_route(db, route_id, excluded_active=True)
    if payload.name is not None:
        route.name = payload.name
    if "description" in payload.model_fields_set:
        route.description = payload.description
    if payload.spots is not None:
        points = _validate_panel_points(db, payload.spots)
        route.points.clear()
        db.flush()
        route.points = [RoutePoint(tourist_spot_id=spot_id, position=index) for index, spot_id in enumerate(points)]
    record_audit(db, AuditLog, actor_id=claims["sub"], action="update_route",
                 entity="route", entity_id=str(route_id))
    route_changed(db, route.id)
    db.commit()
    return _detail(route, prize_caller)


@router.delete("/gamification/routes/{route_id}", status_code=204, dependencies=[Depends(require_admin)])
def panel_archive_route(route_id: int, claims: dict = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    route = _resolve_route(db, route_id, excluded_active=True)
    route.is_active = False
    route.is_removed = True
    record_audit(db, AuditLog, actor_id=claims["sub"], action="remove_route",
                 entity="route", entity_id=str(route_id))
    route_changed(db, route.id)
    db.commit()
