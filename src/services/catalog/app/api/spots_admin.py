"""Endpoints administrativos de pontos turísticos (RF11–RF15) — T028."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy.orm import Session

from services.catalog.app.api.routes import route_changed
from services.catalog.app.api.spots import _spot_query, spot_detail
from services.catalog.app.core.deps import get_db, require_role
from services.catalog.app.models.audit import AuditLog
from services.catalog.app.models.route import RoutePoint
from services.catalog.app.models.spot import (
    Category,
    Event,
    OpeningSchedule,
    SpotCategory,
    SpotStatus,
    TouristSpot,
)
from shared.audit import record_audit
from shared.chatbot_client import refresh_index
from shared.errors import ApiError
from shared.logging import log_event
from shared.notifications_client import dispatch

router = APIRouter(tags=["tourist-spots (admin)"])
logger = logging.getLogger("catalog")

require_admin = require_role("admin")


def _index_spot(db: Session, spot: TouristSpot, *, operation: str = "upsert") -> None:
    """Rebuild do embedding do ponto no chatbot — fire-and-forget (D-08)."""
    status_ = spot.status.value if hasattr(spot.status, "value") else spot.status
    db.flush()
    windows = db.query(OpeningSchedule).filter(OpeningSchedule.spot_id == spot.id).order_by(
        OpeningSchedule.day_of_week, OpeningSchedule.opens_at,
    )
    schedule = "; ".join(f"{row.day_of_week}: {row.opens_at}-{row.closes_at}" for row in windows)
    items = [
        {
            "source_type": "tourist_spot",
            "source_id": spot.id,
            "spot_id": spot.id,
            "title": spot.name,
            "description": spot.description,
            "status": status_,
            "latitude": float(spot.latitude),
            "longitude": float(spot.longitude),
            "operation": operation,
            "schedule_text": schedule[:500],
        }
    ]
    if operation == "delete":
        items.extend({
            "source_type": "event", "source_id": event.id, "spot_id": spot.id,
            "title": event.title, "operation": "delete",
        } for event in db.query(Event).filter(Event.tourist_spot_id == spot.id))
    refresh_index(items, db=db)


def _hide_spot_from_routes(db: Session, spot_id: str) -> None:
    points = db.query(RoutePoint).filter(RoutePoint.tourist_spot_id == spot_id, RoutePoint.is_active.is_(True))
    route_ids = {point.route_id for point in points}
    points.update({"is_active": False})
    for route_id in sorted(route_ids):
        route_changed(db, route_id)


class TouristSpotCreate(BaseModel):
    """Duas formas aceitas no mesmo endpoint:
    - pública/legada: ``category_ids`` + ``address`` obrigatório;
    - painel (SPE-03): ``categories`` (chaves do catálogo), ``status``
      opcional e ``schedule`` (weekday/opensAt/closesAt) obrigatório."""

    name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=2000)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address: str | None = Field(default=None, min_length=1, max_length=500)
    image_url: HttpUrl | None = None
    duration_minutes: int | None = Field(default=None, gt=0)
    category_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    # Forma do painel:
    categories: list[str] | None = None
    status: str | None = None
    schedule: list[dict] | None = None
    tolerance_radius_m: int | None = Field(default=None, ge=1)
    toleranceRadiusM: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_shape(self) -> TouristSpotCreate:
        panel = self.categories is not None or self.schedule is not None
        legacy = self.category_ids is not None
        if panel == legacy:
            raise ValueError("Informe exatamente uma forma: category_ids (pública) ou categories+schedule (painel).")
        return self


class TouristSpotUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    address: str | None = Field(default=None, min_length=1, max_length=500)
    image_url: HttpUrl | None = None
    duration_minutes: int | None = Field(default=None, gt=0)
    category_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    # Forma do painel (parcial):
    categories: list[str] | None = None
    schedule: list[dict] | None = None
    status: str | None = None
    tolerance_radius_m: int | None = Field(default=None, ge=1)
    toleranceRadiusM: int | None = Field(default=None, ge=1)


class StatusUpdate(BaseModel):
    status: SpotStatus


class ScheduleWindow(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    opens_at: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    closes_at: str | None = Field(default=None, pattern=r"^(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)$")
    all_day: bool = False

    @model_validator(mode="after")
    def validate_window(self) -> ScheduleWindow:
        if self.all_day:
            if self.opens_at not in (None, "00:00") or self.closes_at not in (None, "24:00"):
                raise ValueError("Uma janela de 24h ocupa o dia inteiro.")
            self.opens_at, self.closes_at = "00:00", "24:00"
        elif not self.opens_at or not self.closes_at or self.closes_at <= self.opens_at:
            raise ValueError("Informe um intervalo crescente no mesmo dia.")
        return self


class ScheduleUpdate(BaseModel):
    schedule: list[ScheduleWindow] = Field(max_length=168)


def _validate_schedule(rows: list[tuple[int, str, str]]) -> None:
    by_day: dict[int, list[tuple[str, str]]] = {}
    for day, opens, closes in rows:
        by_day.setdefault(day, []).append((opens, closes))
    for windows in by_day.values():
        windows = sorted(windows)
        for (_, end_a), (start_b, _) in zip(windows, windows[1:], strict=False):
            if end_a > start_b:
                raise ApiError(
                    code="schedule_overlap",
                    message="Janelas de funcionamento se sobrepõem no mesmo dia.",
                    status_code=422,
                )


def valid_categories(db: Session, category_ids: list[str]) -> list[str]:
    ids = list(dict.fromkeys(category_ids))
    active = db.query(Category).filter(Category.id.in_(ids), Category.is_active.is_(True)).count()
    if not ids or len(ids) != active:
        raise ApiError("invalid_categories", "Selecione ao menos uma categoria ativa.", 422)
    return ids


def _resolve_spot_any(db: Session, spot_id: str) -> TouristSpot | None:
    """Resolve o ponto por id numérico do painel ou UUID público."""
    try:
        spot_n = int(spot_id)
    except ValueError:
        return _spot_query(db).filter(TouristSpot.id == spot_id).first()
    from services.catalog.app.api.panel_adapter import resolve_spot  # noqa: PLC0415

    try:
        return resolve_spot(db, spot_n)
    except ApiError:
        return None


def _as_status(value: str) -> SpotStatus:
    """Aceita o snake_case público e o camelCase do painel."""
    try:
        return SpotStatus(value)
    except ValueError:
        from services.catalog.app.api.panel_adapter import resolve_status_camel  # noqa: PLC0415

        return resolve_status_camel(value)


def _panel_not_found(db: Session, *, message: str = "Ponto turístico não encontrado."):
    return ApiError(code="not_found", message=message, status_code=404)


@router.post("/tourist-spots", status_code=status.HTTP_201_CREATED)
def create_spot(
    payload: TouristSpotCreate,
    claims: dict = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    panel_body = payload.categories is not None
    panel_keys: list[str] = payload.categories or []
    if panel_body:
        from services.catalog.app.api.panel_adapter import apply_schedule_entries, resolve_status_camel  # noqa: PLC0415

        categories = _panel_category_ids(db, panel_keys)
        incoming_status = resolve_status_camel(payload.status or "open")
    else:
        if payload.category_ids is None:
            raise ApiError("invalid_categories", "Selecione ao menos uma categoria ativa.", 422)
        categories = valid_categories(db, payload.category_ids)
        incoming_status = SpotStatus.open
    tolerance_radius_m = (payload.tolerance_radius_m if payload.tolerance_radius_m is not None
                          else payload.toleranceRadiusM)
    spot = TouristSpot(
        name=payload.name,
        description=payload.description,
        latitude=payload.latitude,
        longitude=payload.longitude,
        tolerance_radius_m=tolerance_radius_m,
        status=incoming_status,
        address=payload.address,
        image_url=str(payload.image_url) if payload.image_url else None,
        duration_minutes=payload.duration_minutes,
    )
    db.add(spot)
    db.flush()
    for category_id in categories:
        db.add(SpotCategory(spot_id=spot.id, category_id=category_id))
    if panel_body and payload.schedule is not None:
        from services.catalog.app.api.panel_adapter import apply_schedule_entries  # noqa: PLC0415

        if not payload.schedule:
            raise ApiError("invalid_schedule", "Informe ao menos uma janela de funcionamento.", 422)
        apply_schedule_entries(db, spot, payload.schedule)
    record_audit(db, AuditLog, actor_id=claims["sub"], action="create_spot",
                 entity="tourist_spot", entity_id=spot.id, payload={"name": payload.name})
    log_event(logging.getLogger("catalog"), "spot_created", spot_id=spot.id, actor_id=claims["sub"])
    # RF37: inscritos nas categorias do ponto recebem notificação (fire-and-forget)
    if payload.category_ids:
        dispatch(db=db, kind="new_spot", source_id=spot.id, title=spot.name, body=spot.description,
                 category_ids=categories, payload={"tourist_spot_id": spot.id})
    _index_spot(db, spot)
    db.commit()
    if panel_body:
        from services.catalog.app.api.panel_adapter import panel_spot_view  # noqa: PLC0415

        return panel_spot_view(db, spot)
    return {"id": spot.id, "name": spot.name, "status": spot.status.value}


def _panel_category_ids(db: Session, categories: list[str]) -> list[str]:
    from services.catalog.app.api.panel_adapter import _resolve_categories  # noqa: PLC0415

    return _resolve_categories(db, categories)


@router.patch("/tourist-spots/{spot_id}")
def update_spot(
    spot_id: str,
    payload: TouristSpotUpdate,
    claims: dict = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    spot = _resolve_spot_any(db, spot_id)
    if spot is None:
        raise ApiError(code="not_found", message="Ponto turístico não encontrado.", status_code=404)
    panel_fields = {"categories", "schedule", "status", "toleranceRadiusM"}
    panel_body = bool(set(payload.model_fields_set) & panel_fields)
    if payload.status is not None:
        _status_transition(db, spot, payload.status)
    for field in ("name", "description", "latitude", "longitude", "address"):
        value = getattr(payload, field, None)
        if value is not None:
            setattr(spot, field, value)
    for field in ("image_url", "duration_minutes", "tolerance_radius_m"):
        if field in payload.model_fields_set:
            value = getattr(payload, field)
            setattr(spot, field, str(value) if field == "image_url" and value else value)
    if "toleranceRadiusM" in payload.model_fields_set:
        spot.tolerance_radius_m = payload.toleranceRadiusM
    if payload.category_ids is not None:
        categories = valid_categories(db, payload.category_ids)
        db.query(SpotCategory).filter(SpotCategory.spot_id == spot.id).delete()
        for category_id in categories:
            db.add(SpotCategory(spot_id=spot.id, category_id=category_id))
    if payload.categories is not None:
        categories = _panel_category_ids(db, list(payload.categories))
        db.query(SpotCategory).filter(SpotCategory.spot_id == spot.id).delete()
        for category_id in categories:
            db.add(SpotCategory(spot_id=spot.id, category_id=category_id))
    if payload.schedule is not None:
        if not payload.schedule:
            raise ApiError("invalid_schedule", "Informe ao menos uma janela de funcionamento.", 422)
        from services.catalog.app.api.panel_adapter import apply_schedule_entries  # noqa: PLC0415

        apply_schedule_entries(db, spot, payload.schedule)
    record_audit(db, AuditLog, actor_id=claims["sub"], action="update_spot",
                 entity="tourist_spot", entity_id=spot.id)
    _index_spot(db, spot)
    db.commit()
    if panel_body:
        from services.catalog.app.api.panel_adapter import panel_spot_view  # noqa: PLC0415

        return panel_spot_view(db, spot)
    return {"id": spot.id, "name": spot.name, "status": spot.status.value}


def _status_transition(db: Session, spot: TouristSpot, value: str) -> None:
    if spot.status == SpotStatus.permanently_closed:
        raise ApiError(
            code="invalid_status_transition",
            message="Ponto fechado permanentemente não pode mudar de status.",
            status_code=409,
        )
    spot.status = _as_status(value)


@router.delete("/tourist-spots/{spot_id}", status_code=204)
def remove_spot(spot_id: str, claims: dict = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    """Remoção lógica (RF12): rotas ativas não quebram (edge case da spec)."""
    spot = _resolve_spot_any(db, spot_id)
    if spot is None:
        raise ApiError(code="not_found", message="Ponto turístico não encontrado.", status_code=404)
    spot.is_removed = True
    _hide_spot_from_routes(db, spot.id)
    record_audit(db, AuditLog, actor_id=claims["sub"], action="remove_spot",
                 entity="tourist_spot", entity_id=spot.id)
    _index_spot(db, spot, operation="delete")
    db.commit()


@router.put("/tourist-spots/{spot_id}/schedule")
def set_schedule(
    spot_id: str,
    payload: ScheduleUpdate,
    claims: dict = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    spot = _spot_query(db).filter(TouristSpot.id == spot_id).with_for_update().first()
    if spot is None:
        raise ApiError(code="not_found", message="Ponto turístico não encontrado.", status_code=404)
    existing = sorted(
        (row.day_of_week, row.opens_at, row.closes_at)
        for row in db.query(OpeningSchedule).filter(OpeningSchedule.spot_id == spot_id).all()
    )
    rows = sorted((row.day_of_week, row.opens_at or "", row.closes_at or "") for row in payload.schedule)
    _validate_schedule(rows)
    response = {"id": spot_id, "schedule": payload.model_dump()["schedule"]}
    if rows == existing:
        return response
    db.query(OpeningSchedule).filter(OpeningSchedule.spot_id == spot_id).delete()
    for day, opens, closes in rows:
        db.add(
            OpeningSchedule(
                spot_id=spot_id,
                day_of_week=day, opens_at=opens, closes_at=closes,
            )
        )
    record_audit(db, AuditLog, actor_id=claims["sub"], action="set_schedule",
                 entity="tourist_spot", entity_id=spot_id)
    _index_spot(db, spot)
    db.commit()
    return response


@router.patch("/tourist-spots/{spot_id}/status")
def set_status(
    spot_id: str,
    payload: StatusUpdate,
    claims: dict = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    spot = _spot_query(db).filter(TouristSpot.id == spot_id).with_for_update().first()
    if spot is None:
        raise ApiError(code="not_found", message="Ponto turístico não encontrado.", status_code=404)
    if spot.status == SpotStatus.permanently_closed:
        # permanently_closed é estado terminal (data-model.md)
        raise ApiError(
            code="invalid_status_transition",
            message="Ponto fechado permanentemente não pode mudar de status.",
            status_code=409,
        )
    spot.status = payload.status
    if spot.status == SpotStatus.permanently_closed:
        _hide_spot_from_routes(db, spot.id)
    record_audit(db, AuditLog, actor_id=claims["sub"], action="set_status",
                 entity="tourist_spot", entity_id=spot_id, payload={"status": payload.status.value})
    _index_spot(db, spot, operation="delete" if spot.status == SpotStatus.permanently_closed else "upsert")
    db.commit()
    return {"id": spot.id, "status": spot.status.value}


@router.get("/admin/tourist-spots/{spot_id}", dependencies=[Depends(require_admin)])
def get_spot_admin(spot_id: str, db: Session = Depends(get_db)) -> dict:
    spot = _spot_query(db).filter(TouristSpot.id == spot_id).first()
    if spot is None:
        raise ApiError(code="not_found", message="Ponto turístico não encontrado.", status_code=404)
    return spot_detail(db, spot, public=False).model_dump()


@router.get("/admin/tourist-spots", dependencies=[Depends(require_admin)])
def list_spots_admin(db: Session = Depends(get_db)) -> dict:
    return {"items": [spot_detail(db, spot, public=False).model_dump()
                      for spot in _spot_query(db).order_by(TouristSpot.name)]}
