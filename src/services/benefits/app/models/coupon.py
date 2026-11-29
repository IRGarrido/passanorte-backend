from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from services.benefits.app.db import Base


class Coupon(Base):
    __tablename__ = "coupons"
    __table_args__ = (
        CheckConstraint("cost >= 1", name="ck_coupon_cost"),
        CheckConstraint("availability >= 0", name="ck_coupon_availability"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    partner_id: Mapped[str] = mapped_column(ForeignKey("benefits.partners.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    benefit: Mapped[str] = mapped_column(Text)
    conditions: Mapped[str] = mapped_column(Text)
    cost: Mapped[int] = mapped_column(Integer)
    availability: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Redemption(Base):
    __tablename__ = "redemptions"
    __table_args__ = (
        UniqueConstraint("tourist_id", "coupon_id", name="uq_redemption_tourist_coupon"),
        UniqueConstraint("tourist_id", "idempotency_key", name="uq_redemption_idempotency"),
        CheckConstraint("cost >= 1", name="ck_redemption_cost"),
        CheckConstraint("balance_after >= 0", name="ck_redemption_balance"),
        CheckConstraint("(used_at IS NULL AND validated_by IS NULL) OR "
                        "(used_at IS NOT NULL AND validated_by IS NOT NULL)", name="ck_redemption_usage"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    tourist_id: Mapped[str] = mapped_column(String(36), index=True)
    coupon_id: Mapped[str] = mapped_column(ForeignKey("benefits.coupons.id"))
    partner_id: Mapped[str] = mapped_column(ForeignKey("benefits.partners.id"))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    code: Mapped[str] = mapped_column(String(32), unique=True)
    snapshot: Mapped[dict] = mapped_column(JSON)
    cost: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validated_by: Mapped[str | None] = mapped_column(String(36))
