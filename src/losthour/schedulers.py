"""What each scheduler does around a change of the clocks.

These rules follow the programs, not their manuals: bench/ runs the real ones through such
nights and compares every single start with what is computed here, for random schedules.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .clocks import MINUTE, Change, minutes, offset, wall
from .schedule import Schedule

EPOCH = datetime(1970, 1, 1)

Rule = Callable[[list[Schedule], Change, int, int], list[list[int]]]
"""From the lines of a crontab, for a stretch of Unix time, to the minutes each one is started."""


def one_by_one(rule: Callable[[Schedule, Change, int, int], list[int]]) -> Rule:
    """For schedulers in which the lines do not influence each other."""
    return lambda lines, change, start, end: [rule(line, change, start, end) for line in lines]


def vixie(lines: list[Schedule], change: Change, start: int, end: int) -> list[list[int]]:
    """The main loop of Vixie cron, which Debian's cron and cronie share.

    After a jump forward it makes up for the skipped minutes, and after a jump back it does not
    repeat them, but both only for lines whose minute and hour do not begin with *. While it
    makes up for them it waits 10 seconds after every minute that had a job. If that takes
    longer than the minute, lines with * can be started a second time.
    """
    found: list[list[int]] = [[] for _ in lines]
    now = start
    queue: list[int] = []

    def clock() -> int:
        return (now + offset(change.zone, now)) // MINUTE

    def add(minute: int, star: bool, fixed: bool) -> None:
        shown = EPOCH + timedelta(minutes=minute)
        for i, line in enumerate(lines):
            if (star if line.star else fixed) and i not in queue and line.fits(shown):
                queue.append(i)

    def start_jobs() -> bool:
        started = bool(queue)
        for i in queue:
            found[i].append(now - now % MINUTE)
        queue.clear()
        return started

    running = virtual = clock()
    while True:
        while clock() == running:  # to the first second of the next minute
            now += MINUTE - now % MINUTE + 1
        if now >= end:
            return found
        running = clock()
        ahead = running - virtual
        if ahead == 1 or ahead > 180 or ahead <= -180:
            virtual = running
            add(running, True, True)
        elif ahead <= 0:
            add(running, True, False)
        else:
            few = ahead <= 5
            if not few:
                add(running, True, False)
            while True:
                if start_jobs():
                    now += 10
                virtual += 1
                add(virtual, few, True)
                if virtual >= running or (not few and clock() != running):
                    break
        start_jobs()


def every_minute(schedule: Schedule, change: Change, start: int, end: int) -> list[int]:
    """Looks at the clock on the wall once a minute, and remembers nothing."""
    return [t for t in range(start, end, MINUTE) if schedule.fits(wall(change.zone, t))]


def busybox(schedule: Schedule, change: Change, start: int, end: int) -> list[int]:
    """The same, with its own reading of the days."""
    return [t for t in range(start, end, MINUTE) if schedule.fits(wall(change.zone, t), True, True)]


def is_unsafe(schedule: Schedule, change: Change) -> bool:
    """Steps without an end in a timer (2/12, 0/20), with a systemd before v263.

    After 14:00, 2/12 counts on to hour 26. That is taken to the next day, which already has the
    other offset; its midnight with that offset can be 23:00 of the day before, and so on. After
    1,000 rounds systemd gives up, and the timer is never started again. Where the clocks change
    at midnight, minutes like 0/20 do the same after 23:40; v255 then took a time in the past
    for the next one and started the job again and again. In autumn a start can move.
    What exactly happens is not computed here, only that it may (bench/real_timers.sh).
    """
    first = change.first
    if not schedule.on_day(first - timedelta(days=1)):
        return False
    if schedule.endless_minutes and 23 in schedule.hours and first.hour == 0:
        return True
    midnight = first.replace(hour=0, minute=0)
    beyond = schedule.overflow
    return beyond is not None and midnight + timedelta(hours=beyond) >= first


def systemd(schedule: Schedule, change: Change, start: int, end: int) -> list[int]:
    """Goes from one time on the wall to the next: a repeated hour comes once, for every line."""
    again = range(0) if change.forward else range(change.at, change.at + change.size)
    return [t for t in every_minute(schedule, change, start, end) if t not in again]


def apscheduler(schedule: Schedule, change: Change, start: int, end: int) -> list[int]:
    """Moves the first skipped time behind the gap and goes on from there."""
    runs = every_minute(schedule, change, start, end)
    gap = minutes(change.first, change.last) if change.forward else []
    skipped = [n for n, minute in enumerate(gap) if schedule.fits(minute)]
    if not skipped:
        return runs
    moved = change.at + skipped[0] * MINUTE
    return sorted([t for t in runs if not change.at <= t <= moved] + [moved])


def kubernetes(schedule: Schedule, change: Change, start: int, end: int) -> list[int]:
    """Follows Next() of robfig/cron v3.0.1 step by step.

    It is every_minute(), but it looks at the date again only when it sees the hour 0. Where the
    clocks change at midnight there is no such hour, and a job can come on the wrong day or be
    left out.
    """
    zone = change.zone

    def moment(wanted: datetime) -> int:
        """time.Date of Go: what it answers for a time that does not exist."""
        as_utc = int(wanted.replace(tzinfo=timezone.utc).timestamp())
        shift = offset(zone, as_utc)
        if (as_utc >= change.at) != (as_utc - shift >= change.at):
            shift = offset(zone, as_utc - shift)
        return as_utc - shift

    def day(t: int) -> datetime:
        return wall(zone, t).replace(hour=0, minute=0, second=0)

    def following(t: int) -> int | None:
        t, touched = t + 1, False
        while t < end:
            if wall(zone, t).month not in schedule.months:
                t = moment((day(t).replace(day=1) + timedelta(days=32)).replace(day=1))
                touched = True
                continue
            again = False
            while not again and not schedule.on_day(wall(zone, t), strict=True) and t < end:
                t = moment((day(t) if not touched else wall(zone, t)) + timedelta(days=1))
                touched = True
                hour = wall(zone, t).hour
                if hour:
                    t += ((24 if hour > 12 else 0) - hour) * 3600
                again = wall(zone, t).day == 1
            while not again and wall(zone, t).hour not in schedule.hours:
                t = (t if touched else moment(wall(zone, t).replace(minute=0, second=0))) + 3600
                touched = True
                again = wall(zone, t).hour == 0
            while not again and wall(zone, t).minute not in schedule.minutes:
                t = (t if touched else t - t % MINUTE) + MINUTE
                touched = True
                again = wall(zone, t).minute == 0
            if not again and t % MINUTE:
                t += MINUTE - t % MINUTE
                touched = again = True
            if not again:
                return t if t < end else None
        return None

    runs, t = [], following(start - 1)
    while t is not None:
        runs.append(t)
        t = following(t)
    return runs


@dataclass(frozen=True)
class Scheduler:
    key: str
    name: str
    rule: Rule
    strict_days: bool = False
    even_days: bool = False


SCHEDULERS = {
    s.key: s
    for s in (
        Scheduler("cron", "cron of Debian and Ubuntu", vixie),
        Scheduler("cronie", "cronie (Fedora, RHEL, Arch)", vixie),
        Scheduler("busybox", "BusyBox crond (Alpine)", one_by_one(busybox), True, True),
        Scheduler("systemd", "systemd timer", one_by_one(systemd)),
        Scheduler("kubernetes", "Kubernetes CronJob", one_by_one(kubernetes), True),
        Scheduler("apscheduler", "APScheduler 3 (Python)", one_by_one(apscheduler)),
    )
}
