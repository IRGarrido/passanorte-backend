from datetime import datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from services.auth.app.db import Base


class TouristAccess(Base):
    """Source record for tourist logins; persisted in the same transaction as outbox/session."""
    __tablename__ = "tourist_accesses"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
