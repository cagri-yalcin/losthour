"""A line of a crontab: the five fields, or one of the names that begin with @."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

NAMES_OF_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec"
NAMES_OF_DAYS = "sun mon tue wed thu fri sat"
MONTHS = {n: i for i, n in enumerate(NAMES_OF_MONTHS.split(), 1)}
DAYS = {n: i for i, n in enumerate(NAMES_OF_DAYS.split())}
FIELDS: tuple[tuple[str, int, int, dict[str, int]], ...] = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of the month", 1, 31, {}),
    ("month", 1, 12, MONTHS),
    ("day of the week", 0, 7, DAYS),
)
NAMES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


class ScheduleError(ValueError):
    """The schedule cannot be read."""


def _number(text: str, name: str, first: int, last: int, words: dict[str, int]) -> int:
    value = words.get(text.lower())
    if value is None:
        if not (text.isascii() and text.isdigit()):
            raise ScheduleError(f'"{text}" is no {name}')
        value = int(text)
    if not first <= value <= last:
        raise ScheduleError(f"the {name} is {value}, and has to be from {first} to {last}")
    return value


def _field(
    text: str, name: str, first: int, last: int, words: dict[str, int], zero: bool = False
) -> frozenset[int]:
    found: set[int] = set()
    for part in text.split(","):
        span, slash, step = part.partition("/")
        every = _number(step, f"step for the {name}", 1, last + 1, {}) if slash else 1
        low, dash, high = span.partition("-")
        if span == "*":
            a, b = 0 if zero else first, last
        else:
            a = _number(low, name, first, last, words)
            b = _number(high, name, first, last, words) if dash else a
            if slash and not dash:
                raise ScheduleError(
                    f'"{part}": the programs do not agree on what this means; write a range'
                )
        if a > b:
            raise ScheduleError(f'"{part}" goes backwards')
        found.update(range(a, b + 1, every))
    return frozenset(found) - ({0} if zero else set())


@dataclass(frozen=True)
class Schedule:
    text: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    busybox_days: frozenset[int]
    """BusyBox counts */2 from 0, so it means the even days there and the odd ones elsewhere."""
    either_day: bool
    """Both day fields are given, and one of them is enough."""
    either_day_strict: bool
    """The same where */2 counts as given. The programs do not agree on that."""
    star: bool
    """The minute or the hour begins with *. Vixie cron treats such a line in another way."""

    overflow: int | None = None
    """Only for systemd: for hours like 2/12, the hour of the next day it counts on to (14 + 12)."""

    endless_minutes: bool = False
    """Only for systemd: minutes like 0/20, which count on beyond 59."""

    without_steps: str = ""
    """Only for systemd: the same times with lists in the place of such steps."""

    @classmethod
    def parse(cls, text: str) -> Schedule:
        line = NAMES.get(text.strip().lower(), text)
        parts = line.split()
        if len(parts) != 5:
            raise ScheduleError(f'"{text.strip()}" does not have five fields')
        minutes, hours, days, months, weekdays = (
            _field(part, *field) for part, field in zip(parts, FIELDS, strict=True)
        )
        return cls(
            text=text.strip(),
            minutes=minutes,
            hours=hours,
            days=days,
            months=months,
            busybox_days=_field(parts[2], *FIELDS[2], zero=True),
            weekdays=frozenset(d % 7 for d in weekdays),
            either_day=not parts[2].startswith("*") and not parts[4].startswith("*"),
            either_day_strict=parts[2] != "*" and parts[4] != "*",
            star=parts[0].startswith("*") or parts[1].startswith("*"),
        )

    def fits(self, wall: datetime, strict: bool = False, busybox: bool = False) -> bool:
        """Is this what the clock on the wall has to show?"""
        return (
            wall.minute in self.minutes
            and wall.hour in self.hours
            and self.on_day(wall, strict, busybox)
        )

    def on_day(self, wall: datetime, strict: bool = False, busybox: bool = False) -> bool:
        if wall.month not in self.months:
            return False
        day = wall.day in (self.busybox_days if busybox else self.days)
        weekday = wall.isoweekday() % 7 in self.weekdays
        either = self.either_day_strict if strict else self.either_day
        return (day or weekday) if either else (day and weekday)
