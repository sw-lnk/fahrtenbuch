"""Local time handling. Trip times are stored as naive local time 'YYYY-MM-DDTHH:MM'."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .settings import Settings

MINUTE_FMT = "%Y-%m-%dT%H:%M"


def now_local(settings: Settings) -> str:
    return datetime.now(ZoneInfo(settings.timezone)).strftime(MINUTE_FMT)


def fmt_dt(value: str | None) -> str:
    """'2026-11-30T14:05' -> '30.11.2026 14:05'."""
    if not value:
        return "–"
    try:
        return datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return value


def fmt_km(value: int | None) -> str:
    if value is None:
        return "–"
    return f"{value:,}".replace(",", ".")
