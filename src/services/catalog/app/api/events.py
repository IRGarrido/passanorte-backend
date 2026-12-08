"""Endpoints administrativos de eventos e categorias (RF15/RF29) — T029."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, status
from pydantic import AliasChoices, BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from services.catalog.app.api.spots import _spot_query
from services.catalog.app.core.deps import get_db, get_optional_user, require_role
from services.catalog.app.core.discovery import event_body, event_time, upcoming
from services.catalog.app.models.audit import AuditLog
from services.catalog.app.models.spot import Event, SpotCategory, SpotStatus, TouristSpot
from shared.audit import record_audit
from shared.chatbot_client import refresh_index
from shared.errors import ApiError
from shared.notifications_client import dispatch

router = APIRouter(tags=["events (admin)"])
development_router = APIRouter(tags=["internal"])

require_admin = require_role("admin")


class EventCreate(BaseModel):
    """Duas formas no mesmo endpoint:
    - pública/legada: ``tourist_spot_id`` (uuid), ``title``, ``starts_at``;
    - painel (SPE-04): ``spotId`` (id numérico) + ``occurrenceDate`` (date)."""

    tourist_spot_id: str | None = None
    spot_id: int | None = Field(default=None, validation_alias=AliasChoices("spotId", "spot_id"))
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=2000)
    starts_at: datetime | None = Field(default=None, validation_alias=AliasChoices("starts_at", "occurs_at"))
    occurrence_date: str | None = Field(default=None, validation_alias=AliasChoices("occurrenceDate", "date"))
    ends_at: datetime | None = None
    ticket_price: float | None = Field(default=None, ge=0, validation_alias=AliasChoices("ticket_price", "ticketPrice"))

    @model_validator(mode="after")
    def _validate_shape(self) -> EventCreate:
        self.panel_body = self.occurrence_date is not None or self.spot_id is not None
        if self.panel_body:
            if self.spot_id is None or not self.occurrence_date or self.ticket_price is None:
                raise ValueError("Painel: informe spotId, occurrenceDate e ticketPrice.")
        else:
            if not self.tourist_spot_id or not self.title or self.starts_at is None or self.ticket_price is None:
                raise ValueError("Informe título, ponto de vínculo, início e preço.")
        return self

    panel_body: bool = False


class EventUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, min_length=1, max_length=2000)
    starts_at: datetime | None = Field(default=None, validation_alias=AliasChoices("starts_at", "occurs_at"))
    ends_at: datetime | None = None
    ticket_price: float | None = Field(default=None, ge=0, validation_alias=AliasChoices("ticket_price", "ticketPrice"))
    # Painel (SPE-04) — campos opcionais; omitido permanece:
    spot_id: int | None = Field(default=None, validation_alias=AliasChoices("spotId", "spot_id"))
    occurrence_date: str | None = Field(default=None, validation_alias=AliasChoices("occurrenceDate", "date"))


class NotifySubscribersPayload(BaseModel):
    event_id: str


@router.get("/events")
def list_events(
    tourist_spot_id: str | None = None,
    spotId: int | None = None,
    from_date: datetime | None = None,
    claims: dict | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict:
    """Lista pública de eventos com filtros por ponto e data (RF16).

    Ramificação do painel (SPE-04): operador admin recebe a visão do painel
    (camelCase, ids numéricos, TODOS os eventos — inclusive passados)."""
    if claims and claims.get("role") in ("admin", "employee"):
        from services.catalog.app.api import panel_adapter  # noqa: PLC0415

        return {"items": panel_adapter.panel_list_events(db, spotId)}
    query = db.query(Event).join(TouristSpot).filter(
        upcoming(), TouristSpot.is_removed.is_(False), TouristSpot.status != SpotStatus.permanently_closed,
    ).order_by(Event.occurs_at, Event.id)
    if tourist_spot_id:
        query = query.filter(Event.tourist_spot_id == tourist_spot_id)
    if from_date:
        query = query.filter(Event.occurs_at >= event_time(from_date))
    return {"items": [event_body(event) for event in query]}


@router.get("/admin/events", dependencies=[Depends(require_admin)])
def list_events_admin(db: Session = Depends(get_db)) -> dict:
    return {"items": [event_body(event) for event in db.query(Event).order_by(Event.occurs_at, Event.id)]}


def _index_event(db: Session, event: Event, *, operation: str = "upsert") -> None:
    spot = db.get(TouristSpot, event.tourist_spot_id)
    if spot is None or spot.is_removed or spot.status == SpotStatus.permanently_closed:
        operation = "delete"
    refresh_index([{
        **event_body(event), "source_type": "event", "source_id": event.id,
        "spot_id": event.tourist_spot_id, "operation": operation,
    }], db=db)


def _validate_period(start: datetime, end: datetime | None) -> None:
    if end is not None and end <= start:
        raise ApiError("invalid_event_period", "O fim precisa ser posterior ao início.", 422)


def _load_spot(db: Session, spot_id: str) -> TouristSpot:
    spot = _spot_query(db).filter(TouristSpot.id == spot_id).first()
    if spot is None:
        raise ApiError(code="not_found", message="Ponto turístico não encontrado.", status_code=404)
    return spot


def _resolve_event_any(db: Session, event_id: str) -> Event | None:
    """Resolve por id numérico do painel ou UUID público."""
    try:
        event_n = int(event_id)
    except ValueError:
        return db.query(Event).filter(Event.id == event_id).first()
    from services.catalog.app.api.panel_adapter import resolve_event  # noqa: PLC0415

    try:
        return resolve_event(db, event_n)
    except ApiError:
        return None


@router.post("/events", status_code=status.HTTP_201_CREATED)
def create_event(
    payload: EventCreate,
    claims: dict = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    if payload.panel_body:
        from services.catalog.app.api.panel_adapter import (  # noqa: PLC0415
            occurrence_start,
            panel_event_view,
            resolve_spot,
        )

        assert payload.spot_id is not None and payload.occurrence_date is not None  # validar do corpo
        assert payload.ticket_price is not None
        spot = resolve_spot(db, payload.spot_id)
        start = occurrence_start(payload.occurrence_date)
        title = (payload.description or "Evento")[:255]
        spot_id, ticket_price = spot.id, payload.ticket_price
    else:
        assert payload.tourist_spot_id is not None and payload.title  # validar do corpo
        assert payload.starts_at is not None and payload.ticket_price is not None
        _load_spot(db, payload.tourist_spot_id)
        start = event_time(payload.starts_at)
        title = payload.title
        spot_id, ticket_price = payload.tourist_spot_id, payload.ticket_price
    end = event_time(payload.ends_at) if payload.ends_at else None
    _validate_period(start, end)
    event = Event(
        tourist_spot_id=spot_id,
        title=title,
        description=payload.description,
        occurs_at=start,
        ends_at=end,
        ticket_price=ticket_price,
    )
    db.add(event)
    db.flush()
    record_audit(db, AuditLog, actor_id=claims["sub"], action="create_event",
                 entity="event", entity_id=event.id, payload={"title": title})
    # RF37: inscritos nas categorias do ponto recebem notificação (fire-and-forget)
    spot_categories = [
        row.category_id for row in db.query(SpotCategory).filter(SpotCategory.spot_id == spot_id).all()
    ]
    dispatch(db=db, kind="new_event", source_id=event.id, title=title,
             body=payload.description, category_ids=spot_categories,
             payload={"event_id": event.id, "tourist_spot_id": spot_id})
    # D-08: rebuild do embedding do evento no chatbot (fire-and-forget)
    _index_event(db, event)
    db.commit()
    if payload.panel_body:
        from services.catalog.app.api.panel_adapter import panel_event_view  # noqa: PLC0415

        return panel_event_view(event)
    return event_body(event)


@router.patch("/events/{event_id}")
def update_event(
    event_id: str,
    payload: EventUpdate,
    claims: dict = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    event = _resolve_event_any(db, event_id)
    if event is None:
        raise ApiError(code="not_found", message="Evento não encontrado.", status_code=404)
    for field in ("title", "description"):
        value = getattr(payload, field)
        if value is not None:
            setattr(event, field, value)
    if payload.spot_id is not None:
        from services.catalog.app.api.panel_adapter import resolve_spot  # noqa: PLC0415

        event.tourist_spot_id = resolve_spot(db, payload.spot_id).id
    if payload.ticket_price is not None:
        event.ticket_price = payload.ticket_price
    if payload.starts_at is not None or payload.occurrence_date is not None or "ends_at" in payload.model_fields_set:
        if payload.occurrence_date is not None:
            from services.catalog.app.api.panel_adapter import occurrence_start  # noqa: PLC0415

            start = occurrence_start(payload.occurrence_date)
        else:
            start = event_time(payload.starts_at) if payload.starts_at is not None else event.occurs_at
        end = event.ends_at
        if "ends_at" in payload.model_fields_set:
            end = event_time(payload.ends_at) if payload.ends_at else None
        _validate_period(start, end)
        event.occurs_at, event.ends_at = start, end
    record_audit(db, AuditLog, actor_id=claims["sub"], action="update_event",
                 entity="event", entity_id=event.id)
    _index_event(db, event)
    db.commit()
    from services.catalog.app.api.panel_adapter import panel_event_view  # noqa: PLC0415

    return panel_event_view(event)


@router.delete("/events/{event_id}", status_code=204)
def remove_event(event_id: str, claims: dict = Depends(require_admin), db: Session = Depends(get_db)) -> None:
    event = _resolve_event_any(db, event_id)
    if event is None:
        # Id numérico vem do painel (corpo unificado); uuid legado mantém o corpo público.
        from shared.panel_contracts import panel_not_found  # noqa: PLC0415

        if event_id.isdigit():
            raise panel_not_found("Evento não encontrado.")
        raise ApiError(code="not_found", message="Evento não encontrado.", status_code=404)
    _index_event(db, event, operation="delete")
    db.delete(event)
    record_audit(db, AuditLog, actor_id=claims["sub"], action="remove_event",
                 entity="event", entity_id=event_id)
    db.commit()


@development_router.post("/internal/events/notify-subscribers", status_code=202)
def notify_subscribers(
    payload: NotifySubscribersPayload, db: Session = Depends(get_db)
) -> dict:
    """Gatilho re-executável: notifica inscritos nas categorias do ponto do evento (RF37, D-05).

    O create_event já dispara diretamente; este endpoint permite reenvio
    idempotente (a dedup por (user, kind, source_id) fica no notifications).
    """
    event = db.query(Event).filter(Event.id == payload.event_id).first()
    if event is None:
        raise ApiError(code="not_found", message="Evento não encontrado.", status_code=404)
    spot_categories = [
        row.category_id
        for row in db.query(SpotCategory).filter(SpotCategory.spot_id == event.tourist_spot_id).all()
    ]
    dispatch(
        db=db,
        kind="new_event",
        source_id=event.id,
        title=event.title,
        body=event.description,
        category_ids=spot_categories,
        payload={"event_id": event.id, "tourist_spot_id": event.tourist_spot_id},
    )
    db.commit()
    return {"event_id": event.id, "categories": len(spot_categories)}
