"""Random schedules on the real programs, compared with the rules of losthour.

sudo python bench/compare.py [LINES PER CHANGE] [SEED] [SCHEDULER ...]
"""

from __future__ import annotations

import random
import sys
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]

import daemons
import libraries

from losthour.clocks import Change, changes
from losthour.schedule import NAMES, Schedule
from losthour.schedulers import SCHEDULERS

ZONES = [
    "Europe/Berlin",
    "Europe/London",
    "America/New_York",
    "America/St_Johns",
    "America/Havana",
    "America/Santiago",
    "Africa/Cairo",
    "Africa/Casablanca",
    "Asia/Beirut",
    "Australia/Lord_Howe",
    "Antarctica/Troll",
    "Pacific/Auckland",
]
AROUND = 6 * 3600
FROM, TO = datetime(2026, 7, 1, tzinfo=timezone.utc), datetime(2028, 7, 1, tzinfo=timezone.utc)


def random_line(rng: random.Random, change: Change) -> str:
    """Mostly near the change, in every way of writing it."""
    near = [m.hour for m in (change.first, change.last)]
    near += [(near[0] - 1) % 24, (near[1] + 1) % 24]

    def minute() -> str:
        a, b = sorted(rng.sample(range(60), 2))
        return rng.choice(
            [
                "*",
                "0",
                str(a),
                str(b),
                "30",
                f"{a},{b}",
                f"{a}-{b}",
                f"*/{rng.randint(2, 45)}",
                f"{a}-{b}/{rng.randint(1, b - a)}",
            ]
        )

    def hour() -> str:
        a, b = sorted(rng.sample(range(24), 2))
        h = rng.choice(near)
        return rng.choice(
            [
                "*",
                str(h),
                str(h),
                str(h),
                f"{min(h, a)}-{max(h, a)}",
                f"*/{rng.randint(1, 9)}",
                f"{a},{b},{h}",
                f"{a}-{b}/{rng.randint(1, b - a)}",
            ]
        )

    if rng.random() < 0.05:
        return rng.choice([n for n in NAMES])
    day = change.first.day
    days = rng.choice(["*"] * 6 + [str(day), f"{day},{day % 28 + 1}", "*/2", "1-15"])
    weekdays = rng.choice(["*"] * 6 + ["0", "6", "1-5", "0,3", str(rng.randint(0, 6))])
    month = rng.choice(["*"] * 6 + [str(change.first.month), "*/2"])
    return f"{minute()} {hour()} {days} {month} {weekdays}"


def main() -> int:
    lines = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    daemons.build()
    libraries.build()
    rng = random.Random(seed)
    only = sys.argv[3:]
    asked: dict[str, int] = {}
    wrong: dict[str, int] = {}
    ask: dict[str, Callable[..., list[list[int]]]] = dict(libraries.LIBRARIES)
    for name in daemons.DAEMONS:
        ask[name] = lambda *a, name=name: daemons.run(name, *a)
    for zone in ZONES:
        for change in changes(ZoneInfo(zone), int(FROM.timestamp()), int(TO.timestamp())):
            start, end = change.at - AROUND, change.at + AROUND
            for name, run in ask.items():
                # Antarctica/Troll jumps two hours. What these two do there is not covered.
                if name in ("apscheduler", "systemd") and change.size > 3600:
                    continue
                if only and name not in only:
                    continue
                written = [random_line(rng, change) for _ in range(lines)]
                # Ubuntu's busybox 1.36.1 crashes on a line that begins with @.
                if name not in ("cron", "cronie"):
                    written = [NAMES.get(line, line) for line in written]
                if name in ("systemd", "apscheduler"):  # they have no "either day"
                    written = [w for w in written if "*" in (w.split()[2], w.split()[4])]
                # A daemon that has just started waits for the next full minute.
                answers = run(written, zone, start - 60, end)
                rules = SCHEDULERS[name].rule(
                    [Schedule.parse(w) for w in written], change, start - 60, end
                )
                for line, real, said in zip(written, answers, rules, strict=True):
                    asked[name] = asked.get(name, 0) + 1
                    real, said = (
                        [t - t % 60 - change.at for t in x if t >= start] for x in (real, said)
                    )
                    if real != said:
                        wrong[name] = wrong.get(name, 0) + 1
                        if wrong[name] <= 10:
                            place = f"{name}, {zone}, {change.first:%Y-%m-%d %H:%M}, {line}"
                            only_real = sorted(set(real) - set(said))[:5]
                            only_said = sorted(set(said) - set(real))[:5]
                            print(f"{place}: really {only_real}, expected {only_said}", flush=True)
    for name, count in asked.items():
        print(f"{name:12} {count:6} schedules, {wrong.get(name, 0)} different")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
