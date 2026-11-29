from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CouponInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    partner_id: str = Field(min_length=1, max_length=36)
    title: str = Field(min_length=1, max_length=255)
    benefit: str = Field(min_length=1, max_length=10000)
    conditions: str = Field(min_length=1, max_length=10000)
    cost: int = Field(ge=1, le=2147483647, strict=True)
    availability: int = Field(ge=1, le=2147483647, strict=True)


class CouponUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    benefit: str | None = Field(default=None, min_length=1, max_length=10000)
    conditions: str | None = Field(default=None, min_length=1, max_length=10000)
    cost: int | None = Field(default=None, ge=1, le=2147483647, strict=True)
    availability: int | None = Field(default=None, ge=1, le=2147483647, strict=True)
    is_active: bool | None = None


class CouponView(BaseModel):
    id: str
    partner_id: str
    partner_name: str
    partner_cnpj: str
    title: str
    benefit: str
    conditions: str
    cost: int
    availability: int
    is_active: bool
    already_redeemed: bool
    redeemable: bool


class CouponList(BaseModel):
    items: list[CouponView]


class RedemptionView(BaseModel):
    id: str
    coupon_id: str
    partner_id: str
    code: str
    qr_svg: str
    snapshot: dict
    cost: int
    balance_after: int
    status: Literal["available", "used"]
    issued_at: datetime
    used_at: datetime | None
    validated_by: str | None

    @field_validator("issued_at", "used_at")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value


class RedemptionList(BaseModel):
    items: list[RedemptionView]


class ValidationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=64)


class ValidationView(BaseModel):
    redemption_id: str
    status: Literal["used"] = "used"
    used_at: datetime
    validated_by: str
