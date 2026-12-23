"""When the clocks of a time zone change, and what they show."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MINUTE = 60


@dataclass(frozen=True)
class Change:
    zone: ZoneInfo
    at: int
    """Unix time of the first moment with the new offset."""
    before: int
    after: int
    """Offsets from UTC in seconds."""

    @property
    def forward(self) -> bool:
        return self.after > self.before

    @property
    def size(self) -> int:
        return abs(self.after - self.before)

    def wall(self, offset: int) -> datetime:
        return datetime.fromtimestamp(self.at + offset, timezone.utc).replace(tzinfo=None)

    @property
    def first(self) -> datetime:
        """The hour that is missing, or comes twice, begins here on the clock on the wall …"""
        return self.wall(min(self.before, self.after))

    @property
    def last(self) -> datetime:
        """… and ends here."""
        return self.wall(max(self.before, self.after))


def offset(zone: ZoneInfo, moment: int) -> int:
    found = datetime.fromtimestamp(moment, zone).utcoffset()
    assert found is not None
    return int(found.total_seconds())


def wall(zone: ZoneInfo, moment: int) -> datetime:
    return datetime.fromtimestamp(moment, zone).replace(tzinfo=None, fold=0)


def changes(zone: ZoneInfo, start: int, end: int) -> list[Change]:
    found = []
    step = 6 * 3600
    low = start
    while low < end:
        high = min(low + step, end)
        before, after = offset(zone, low), offset(zone, high)
        if before != after:
            a, b = low, high
            while b - a > 1:
                middle = (a + b) // 2
                a, b = (middle, b) if offset(zone, middle) == before else (a, middle)
            found.append(Change(zone, b, before, after))
        low = high
    return found


def minutes(first: datetime, last: datetime) -> list[datetime]:
    count = int((last - first).total_seconds()) // MINUTE
    return [first + timedelta(minutes=n) for n in range(count)]
