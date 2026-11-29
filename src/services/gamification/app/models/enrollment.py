"""Enrollment, completion and durable reward intent models."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from services.gamification.app.db import Base


class EnrollmentStatus(str, enum.Enum):
    in_progress = "in_progress"
    completed = "completed"
    withdrawn = "withdrawn"


class RouteEnrollment(Base):
    __tablename__ = "route_enrollments"
    # mesmo user não se inscreve 2× na mesma rota (data-model.md)
    __table_args__ = (UniqueConstraint("user_id", "route_id", name="uq_enrollment_user_route"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    route_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[EnrollmentStatus] = mapped_column(
        String(16), default=EnrollmentStatus.in_progress
    )
    started_at: Mapped[object] = mapped_column(DateTime, default=lambda: datetime.now(UTC))
    completed_at: Mapped[object] = mapped_column(DateTime, nullable=True)


class RouteCompletion(Base):
    __tablename__ = "route_completions"
    __table_args__ = (UniqueConstraint("user_id", "route_id", name="uq_route_completion"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(String(36))
    route_id: Mapped[str] = mapped_column(String(36))
    reward_amount: Mapped[int] = mapped_column()
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CreditIntent(Base):
    __tablename__ = "credit_intents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
