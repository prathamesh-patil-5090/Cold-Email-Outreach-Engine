"""Send days and send windows. Weekends are not send days."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def in_send_window(now: datetime, start: time, end: time) -> bool:
    if now.weekday() >= 5:
        return False
    return start <= now.timetz().replace(tzinfo=None) < end


@dataclass(frozen=True)
class SendWindow:
    """Opening hours per weekday, in the recipient's timezone so DST is followed."""

    timezone: str
    hours: dict[int, tuple[time, time]]

    def bounds(self, day: date) -> tuple[datetime, datetime] | None:
        span = self.hours.get(day.weekday())
        if span is None:
            return None
        zone = ZoneInfo(self.timezone)
        return datetime.combine(day, span[0], tzinfo=zone), datetime.combine(day, span[1], tzinfo=zone)

    def is_open(self, now: datetime) -> bool:
        closes = self.closes_at(now)
        return closes is not None

    def closes_at(self, now: datetime) -> datetime | None:
        """Closing time of the window that is open now, or None when it is closed."""
        span = self.bounds(now.astimezone(ZoneInfo(self.timezone)).date())
        if span is None or not span[0] <= now < span[1]:
            return None
        return span[1]

    def next_open(self, now: datetime) -> datetime | None:
        """Now if the window is open, otherwise the next opening time."""
        first = now.astimezone(ZoneInfo(self.timezone)).date()
        for offset in range(8):
            span = self.bounds(first + timedelta(days=offset))
            if span is None or now >= span[1]:
                continue
            return max(now, span[0])
        return None

    def next_send_day(self, day: date) -> date:
        """The same day, or the first later day this window opens on."""
        for offset in range(7):
            candidate = day + timedelta(days=offset)
            if candidate.weekday() in self.hours:
                return candidate
        return day


def add_business_days(start: date, days: int) -> date:
    if days < 0:
        raise ValueError("days must be >= 0")
    cursor = start
    remaining = days
    while remaining:
        cursor += timedelta(days=1)
        if cursor.weekday() < 5:
            remaining -= 1
    return cursor


def today_in(zone: ZoneInfo, now: datetime | None = None) -> date:
    current = now or datetime.now(zone)
    return current.astimezone(zone).date()
