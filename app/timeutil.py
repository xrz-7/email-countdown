"""Deadline parsing and countdown math (stdlib only)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .errors import BadRequest


@dataclass(frozen=True)
class Countdown:
    total_seconds: int
    ended: bool
    days: int
    hours: int
    minutes: int
    seconds: int
    dd: str
    hh: str
    mm: str
    ss: str
    total_hours: str
    end_local: str
    end_iso: str


def parse_end(value: str) -> datetime:
    text = (value or "").strip()
    if not text:
        raise BadRequest("e is required, e.g. 2026-12-01T15:00:00+08:00")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        end = datetime.fromisoformat(text)
    except ValueError as exc:
        raise BadRequest(
            "e must be ISO-8601 with an offset, e.g. 2026-12-01T15:00:00+08:00"
        ) from exc
    if end.tzinfo is None or end.utcoffset() is None:
        raise BadRequest("e must include a timezone offset, e.g. +08:00")
    return end


def _offset_label(dt: datetime) -> str:
    offset = dt.utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return f"UTC{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def _format_local(dt: datetime) -> str:
    hour = dt.hour % 12 or 12
    meridiem = "AM" if dt.hour < 12 else "PM"
    return (
        f"{dt:%b} {dt.day}, {dt.year} "
        f"{hour}:{dt.minute:02d} {meridiem} ({_offset_label(dt)})"
    )


def compute(end: datetime, now: datetime | None = None) -> Countdown:
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    remaining = int((end - now).total_seconds())
    ended = remaining <= 0
    total = max(0, remaining)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    return Countdown(
        total_seconds=total,
        ended=ended,
        days=days,
        hours=hours,
        minutes=minutes,
        seconds=seconds,
        dd=f"{days:02d}",
        hh=f"{hours:02d}",
        mm=f"{minutes:02d}",
        ss=f"{seconds:02d}",
        total_hours=f"{total // 3600:02d}",
        end_local=_format_local(end),
        end_iso=end.isoformat(),
    )
