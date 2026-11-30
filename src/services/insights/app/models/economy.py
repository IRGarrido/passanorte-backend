from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from services.insights.app.db import Base


class TouristDimension(Base):
    __tablename__ = "tourist_dimensions"
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    country: Mapped[str] = mapped_column(String(120))
    interests: Mapped[list] = mapped_column(JSON)
    version: Mapped[int] = mapped_column(Integer, default=0)
    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class EconomicFact(Base):
    __tablename__ = "economic_facts"
    __table_args__ = (CheckConstraint("amount <> 0", name="ck_economic_nonzero"),)
    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class CouponFact(Base):
    __tablename__ = "coupon_facts"
    redemption_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
