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
from losthour.files import SHORT
from losthour.files import calendar as read_calendar
from losthour.schedule import NAMES, Schedule
from losthour.schedulers import SCHEDULERS, is_unsafe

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


def random_calendar(rng: random.Random, change: Change) -> str:
    """What people write behind OnCalendar=."""
    if rng.random() < 0.1:
        return rng.choice([*SHORT])
    day, month, hour = change.first.day, change.first.month, change.first.hour
    a, b = sorted(rng.sample(range(24), 2))
    m = rng.randrange(60)
    week = ["", "", "", "Sun ", "Mon..Fri ", "Sat,Sun ", "Fri..Sun ", "monday "]
    date = ["", "", f"*-*-{day:02} ", f"*-{month}-* ", "*-*-1..15 ", "*-*-1/2 ", f"{month}-{day} "]
    hours = [
        "*",
        f"{hour:02}",
        f"{hour}",
        f"{a},{b}",
        f"{a}..{b}",
        "0/2",
        f"{a % 20}/3",
        "0/12",
        f"{min(hour, 11)}/12",
        "3/12",
        f"{a % 11},{a % 11 + 1}/12",
        "1..9/2",
    ]
    minutes = ["00", f"{m}", "0/15", f"{m % 40}/20", "10..40/10", "*"]
    time = f"{rng.choice(hours)}:{rng.choice(minutes)}{rng.choice(['', ':00', ':0'])}"
    return f"{rng.choice(week)}{rng.choice(date)}{time}"


def main() -> int:
    lines = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    daemons.build()
    libraries.build()
    rng = random.Random(seed)
    only = sys.argv[3:]
    asked: dict[str, int] = {}
    unsafe = 0
    wrong: dict[str, int] = {}
    ask: dict[str, Callable[..., list[list[int]]]] = dict(libraries.LIBRARIES)
    ask["OnCalendar"] = libraries.timers
    for name in daemons.DAEMONS:
        ask[name] = lambda *a, name=name: daemons.run(name, *a)
    for zone in ZONES:
        for change in changes(ZoneInfo(zone), int(FROM.timestamp()), int(TO.timestamp())):
            start, end = change.at - AROUND, change.at + AROUND
            for name, run in ask.items():
                # Antarctica/Troll jumps two hours. What these two do there is not covered.
                if name in ("apscheduler", "systemd", "OnCalendar") and change.size > 3600:
                    continue
                # On Lord Howe Island (30 minutes) systemd can answer the same time for ever.
                if name == "OnCalendar" and change.size != 3600:
                    continue
                if only and name not in only:
                    continue
                written = [random_line(rng, change) for _ in range(lines)]
                # Ubuntu's busybox 1.36.1 crashes on a line that begins with @.
                if name not in ("cron", "cronie"):
                    written = [NAMES.get(line, line) for line in written]
                if name in ("systemd", "apscheduler"):  # they have no "either day"
                    written = [w for w in written if "*" in (w.split()[2], w.split()[4])]
                if name == "OnCalendar":
                    written = [random_calendar(rng, change) for _ in range(lines)]
                # A daemon that has just started waits for the next full minute.
                answers = run(written, zone, start - 60, end)
                timers = name == "OnCalendar"
                parsed = [read_calendar(w)[0] if timers else Schedule.parse(w) for w in written]
                rule = SCHEDULERS["systemd" if timers else name].rule
                rules = rule(parsed, change, start - 60, end)
                for line, real, said in zip(written, answers, rules, strict=True):
                    asked[name] = asked.get(name, 0) + 1
                    real, said = (
                        [t - t % 60 - change.at for t in x if t >= start] for x in (real, said)
                    )
                    if real != said and timers and is_unsafe(read_calendar(line)[0], change):
                        unsafe += 1  # the program warns of these and computes nothing
                        better = read_calendar(line)[0].without_steps
                        (other,) = run([better], zone, start - 60, end)
                        if said != [t - t % 60 - change.at for t in other if t >= start]:
                            wrong[name] = wrong.get(name, 0) + 1
                            print(f"{zone}, {change.first:%Y-%m-%d}: {better} is no better")
                    elif real != said:
                        wrong[name] = wrong.get(name, 0) + 1
                        if wrong[name] <= 10:
                            place = f"{name}, {zone}, {change.first:%Y-%m-%d %H:%M}, {line}"
                            only_real = sorted(set(real) - set(said))[:5]
                            only_said = sorted(set(said) - set(real))[:5]
                            print(f"{place}: really {only_real}, expected {only_said}", flush=True)
    for name, count in asked.items():
        print(f"{name:12} {count:6} schedules, {wrong.get(name, 0)} different")
    if unsafe:
        print(f"{unsafe} lines of OnCalendar went wrong in systemd, each with a warning,")
        print("and each went right when it was written as losthour says")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
