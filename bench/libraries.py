"""Asks what can be asked directly: systemd, the library of Kubernetes, APScheduler."""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from daemons import BUILD, HERE

DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]


def build() -> None:
    subprocess.run(
        ["go", "build", "-o", BUILD / "kubernetes", "."], cwd=HERE / "kubernetes", check=True
    )


def numbers(field: str, first: int, last: int) -> list[int]:
    found: set[int] = set()
    for part in field.split(","):
        span, _, step = part.partition("/")
        low, _, high = span.partition("-")
        a, b = (first, last) if span == "*" else (int(low), int(high or (last if step else low)))
        found.update(range(a, b + 1, int(step or 1)))
    return sorted(found)


def calendar(line: str) -> str:
    """The same schedule for OnCalendar=, for lines whose day fields are not both given."""
    minute, hour, day, month, weekday = line.split()
    if day != "*" and weekday != "*":
        raise ValueError(
            "OnCalendar has no OR between the day of the month and the day of the week"
        )

    def listed(field: str, first: int, last: int) -> str:
        return "*" if field == "*" else ",".join(f"{n:02}" for n in numbers(field, first, last))

    days = "" if weekday == "*" else ",".join(DAYS[n] for n in numbers(weekday, 0, 6)) + " "
    date = f"*-{listed(month, 1, 12)}-{listed(day, 1, 31)}"
    return f"{days}{date} {listed(hour, 0, 23)}:{listed(minute, 0, 59)}:00"


def systemd(schedules: list[str], zone: str, start: int, end: int) -> list[list[int]]:
    answers = []
    for line in schedules:
        base = datetime.fromtimestamp(start - 1, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        count = (end - start) // 60
        shown = subprocess.run(
            [
                "systemd-analyze",
                "calendar",
                f"--base-time={base}",
                f"--iterations={count}",
                calendar(line),
            ],
            env={"TZ": zone, "PATH": "/usr/bin:/bin", "LC_ALL": "C"},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        # The line in UTC is left out when the zone is UTC at that moment.
        moments = []
        for block in re.split(r"\n(?=\s*(?:Next elapse|Iteration #\d+):)", shown)[1:]:
            text = re.search(r"\(in UTC\): \w+ (\S+ \S+) UTC", block)
            text = text or re.search(r": \w+ (\S+ \S+) (?:UTC|GMT|WET)", block)
            if text:
                moment = datetime.strptime(text[1], "%Y-%m-%d %H:%M:%S").replace(
                    tzinfo=timezone.utc
                )
                moments.append(int(moment.timestamp()))
        answers.append([m for m in moments if start <= m < end])
    return answers


def kubernetes(schedules: list[str], zone: str, start: int, end: int) -> list[list[int]]:
    question = json.dumps({"Schedules": schedules, "Zone": zone, "Start": start, "End": end})
    done = subprocess.run(
        [BUILD / "kubernetes"], input=question, capture_output=True, text=True, check=True
    )
    answers: list[list[int]] = json.loads(done.stdout)
    return answers


def apscheduler(schedules: list[str], zone: str, start: int, end: int) -> list[list[int]]:
    from apscheduler.triggers.cron import CronTrigger

    answers = []
    for line in schedules:
        minute, hour, day, month, weekday = line.split()
        if weekday != "*":  # APScheduler counts from Monday
            weekday = ",".join(DAYS[n].lower() for n in numbers(weekday, 0, 6))
        trigger = CronTrigger(
            minute=minute, hour=hour, day=day, month=month, day_of_week=weekday, timezone=zone
        )
        now, before, found = datetime.fromtimestamp(start, ZoneInfo(zone)), None, []
        while (fire := trigger.get_next_fire_time(before, now)) and fire.timestamp() < end:
            found.append(int(fire.timestamp()))
            before = now = fire
        answers.append(found)
    return answers


LIBRARIES = {"systemd": systemd, "kubernetes": kubernetes, "apscheduler": apscheduler}


def versions() -> dict[str, str]:
    from importlib.metadata import version

    shown = subprocess.run(
        ["systemd-analyze", "--version"], capture_output=True, text=True, check=True
    ).stdout
    module = (HERE / "kubernetes" / "go.mod").read_text()
    return {
        "systemd": shown.split("(")[1].split(")")[0],
        "kubernetes": "robfig/cron " + module.split("cron/v3 ")[1].split()[0],
        "apscheduler": version("apscheduler"),
    }
