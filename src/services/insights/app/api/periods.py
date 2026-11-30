import os
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import Query

from shared.errors import ApiError


def period_range(
    period: str = Query("month", pattern="^(day|week|month|year|custom|all)$"),
    from_: str | None = Query(None, alias="from"), to: str | None = Query(None),
) -> tuple[datetime, datetime]:
    zone = ZoneInfo(os.environ.get("DEPLOYMENT_TIMEZONE", "America/Manaus"))
    now = datetime.now(zone)
    end = now
    if period == "custom":
        try:
            if not from_ or not to:
                raise ValueError()
            start, end = datetime.fromisoformat(from_), datetime.fromisoformat(to)
            start = start.replace(tzinfo=zone) if start.tzinfo is None else start
            end = end.replace(tzinfo=zone) if end.tzinfo is None else end
            if start >= end:
                raise ValueError()
        except ValueError:
            raise ApiError("invalid_period", "Informe intervalo válido [from, to).", 422) from None
    elif from_ or to:
        raise ApiError("invalid_period", "Use period=custom com from e to.", 422)
    elif period == "all":
        start = datetime(1970, 1, 1, tzinfo=zone)
    else:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if period == "week":
            start -= timedelta(days=start.weekday())
        elif period == "month":
            start = start.replace(day=1)
        elif period == "year":
            start = start.replace(month=1, day=1)
    return start.astimezone(UTC), end.astimezone(UTC)
