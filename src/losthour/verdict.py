"""What a change of the clocks does to one line, in words a person needs."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise

from .clocks import MINUTE, Change, wall
from .schedule import Schedule
from .schedulers import Scheduler, is_unsafe

AROUND = 26 * 3600
"""How far before and after the change is looked at, in seconds."""

LOST, TWICE, TOGETHER, PAUSE, MOVED, USUAL = "lost", "twice", "together", "pause", "moved", "usual"
UNSAFE = "unsafe"
PROBLEMS = (UNSAFE, LOST, TWICE, TOGETHER, PAUSE)


@dataclass(frozen=True)
class Verdict:
    kind: str
    wanted: list[datetime] = field(default_factory=list)
    """Times that never come, or that were moved."""
    runs: list[datetime] = field(default_factory=list)
    """What the clock on the wall shows at the starts in question."""
    instead: str = ""

    @property
    def is_problem(self) -> bool:
        return self.kind in PROBLEMS

    def __str__(self) -> str:
        if self.kind == LOST:
            instead = f", one start at {_times(self.runs)}" if self.runs else ""
            return f"{_times(self.wanted)} {_do(self.wanted)} not run{instead}"
        if self.kind == UNSAFE:
            return f"can stop for good; write {self.instead} instead"
        if self.kind == TWICE:
            return f"{_times(self.runs)} {_run(self.runs)} twice"
        if self.kind == TOGETHER:
            return f"started {len(self.runs)} times at {_times(self.runs[:1])}"
        if self.kind == PAUSE:
            minutes = int((self.runs[1] - self.runs[0]).total_seconds()) // 60
            return (
                f"nothing for {minutes // 60} h {minutes % 60:02} min after {_times(self.runs[:1])}"
            )
        if self.kind == MOVED:
            return f"{_times(self.wanted)} {_run(self.wanted)} at {_times(self.runs)}"
        return "as usual"


def _do(moments: list[datetime]) -> str:
    return "do" if len(moments) > 1 else "does"


def _run(moments: list[datetime]) -> str:
    return "run" if len(set(moments)) > 1 else "runs"


def _times(moments: list[datetime]) -> str:
    shown = list(dict.fromkeys(f"{m:%H:%M}" for m in moments))
    return ", ".join(shown[:3]) + (f" and {len(shown) - 3} more" if len(shown) > 3 else "")


def judge(lines: list[Schedule], change: Change, scheduler: Scheduler) -> list[Verdict]:
    start, end = change.at - AROUND, change.at + AROUND
    # A daemon that has just started waits for the next minute, so it is started a little earlier.
    runs = [
        [t for t in row if t >= start] for row in scheduler.rule(lines, change, start - 120, end)
    ]
    return [_judge(*pair, change, scheduler) for pair in zip(lines, runs, strict=True)]


def _judge(line: Schedule, runs: list[int], change: Change, scheduler: Scheduler) -> Verdict:
    zone = change.zone
    first, last = wall(zone, change.at - AROUND), wall(zone, change.at + AROUND)
    count = int((last - first).total_seconds()) // MINUTE
    every = (first + timedelta(minutes=n) for n in range(count))
    wanted = [m for m in every if line.fits(m, scheduler.strict_days, scheduler.even_days)]
    shown = [wall(zone, t) for t in runs]
    if scheduler.key == "systemd" and is_unsafe(line, change):
        return Verdict(UNSAFE, instead=line.without_steps)

    # A job that comes at least as often as the change is long goes on as if nothing had happened.
    hour = timedelta(seconds=max(change.size, 3600))
    begin, finish = change.first - 6 * hour, change.last + 6 * hour
    edges = [begin, *(m for m in wanted if begin <= m <= finish), finish]
    if all(b - a <= hour for a, b in pairwise(edges)):
        for a, b in pairwise(runs):
            if (
                b - a > hour.total_seconds()
                and change.at - 2 * change.size <= a <= change.at + change.size
            ):
                return Verdict(
                    PAUSE, runs=[wall(zone, a), wall(zone, a) + timedelta(seconds=b - a)]
                )
        return Verdict(USUAL)

    missing = sorted((Counter(wanted) - Counter(shown)).elements())
    extra = sorted((Counter(shown) - Counter(wanted)).elements())
    if len(missing) > len(extra):
        return Verdict(LOST, wanted=missing, runs=extra)
    if len(extra) > len(missing):
        return Verdict(TWICE, runs=extra)
    if not missing:
        return Verdict(USUAL)
    same, times = Counter(runs).most_common(1)[0]
    if times > 1:
        return Verdict(TOGETHER, wanted=missing, runs=[wall(zone, same)] * times)
    return Verdict(MOVED, wanted=missing, runs=extra)
