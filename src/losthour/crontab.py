"""Reads the lines of a crontab."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .schedule import Schedule, ScheduleError

SETTING = re.compile(r"\s*[\"']?([A-Za-z_]\w*)[\"']?\s*=")


@dataclass(frozen=True)
class Job:
    number: int
    schedule: Schedule
    command: str


def read(text: str) -> tuple[list[Job], list[str]]:
    """The jobs, and what could not be read."""
    jobs, problems = [], []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        setting = SETTING.match(line)
        if setting:
            if setting[1] in ("CRON_TZ", "TZ"):
                problems.append(
                    f"line {number}: {setting[1]} is not covered; check these lines with --zone"
                )
            continue
        parts = line.split(None, 1 if line.startswith("@") else 5)
        if parts[0].lower() == "@reboot":
            continue
        fields = 1 if line.startswith("@") else 5
        try:
            schedule = Schedule.parse(" ".join(parts[:fields]))
        except ScheduleError as error:
            problems.append(f"line {number}: {error}")
            continue
        jobs.append(Job(number, schedule, parts[fields] if len(parts) > fields else ""))
    return jobs, problems
