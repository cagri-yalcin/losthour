"""Reads what holds schedules: a crontab, a .timer file of systemd, a manifest of Kubernetes."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .schedule import DAYS, NAMES_OF_DAYS, Schedule, ScheduleError

SETTING = re.compile(r"\s*[\"']?([A-Za-z_]\w*)[\"']?\s*=")
KEY = re.compile(r"\s*(?:-\s+)?([A-Za-z]+)\s*:\s*(.*)$")
CRONJOB = re.compile(r"^\s*(?:-\s+)?kind\s*:\s*[\"']?CronJob[\"']?\s*(?:#.*)?$", re.M)
TIMER = re.compile(r"^\s*\[Timer\]\s*$", re.M)


@dataclass(frozen=True)
class Job:
    number: int
    schedule: Schedule
    command: str
    zone: str | None = None
    """Its own time zone, if the file names one."""


Found = tuple[list[Job], list[str]]
"""The jobs, and what could not be read."""


def read(text: str) -> tuple[str | None, list[Job], list[str]]:
    """Also says which scheduler the file is for, if only one reads such files."""
    if TIMER.search(text):
        return ("systemd", *timer(text))
    if CRONJOB.search(text):
        return ("kubernetes", *manifest(text))
    return (None, *crontab(text))


def crontab(text: str) -> Found:
    jobs, problems = [], []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        setting = SETTING.match(line)
        if setting:
            if setting[1] in ("CRON_TZ", "TZ"):
                problems.append(f"line {number}: {setting[1]} is not covered; use --zone")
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


# ------------------------------------------------------------------ Kubernetes


def _plain(value: str) -> str:
    """A scalar of YAML on one line, as manifests write schedules and names."""
    value = value.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        return value[1:end] if end > 0 else value
    return re.split(r"\s+#", value)[0].strip()


def _column(line: str) -> int:
    """Where the key of this line begins; "- kind" begins behind the dash."""
    found = re.match(r"\s*(?:-\s+)*", line)
    return found.end() if found else 0


def _object(lines: list[str], mark: int) -> range:
    """The lines of the mapping to which this one belongs, by their indentation."""
    column = _column(lines[mark])

    def outside(line: str) -> bool:
        if not line.strip() or line.lstrip().startswith("#"):
            return False
        return line.startswith("---") or len(line) - len(line.lstrip()) < column

    begin = end = mark
    while not outside(lines[begin]) and begin and not outside(lines[begin - 1]):
        begin -= 1
    # The first key of an item of a list stands behind a dash, further to the left.
    if not outside(lines[begin]) and begin and _column(lines[begin - 1]) == column:
        begin -= not lines[begin - 1].startswith("---")
    while end + 1 < len(lines) and not outside(lines[end + 1]):
        end += 1
    return range(begin, end + 1)


def manifest(text: str) -> Found:
    """Not a YAML reader: it looks for the three lines that matter, in every CronJob."""
    jobs, problems = [], []
    lines = text.splitlines()
    for mark in (i for i, line in enumerate(lines) if CRONJOB.match(line)):
        column, top, inner = _column(lines[mark]), "", -1
        found: dict[str, tuple[int, str]] = {}
        for i in _object(lines, mark):
            key = KEY.match(lines[i])
            if not key:
                continue
            here = _column(lines[i])
            if here == column:
                top, inner = key[1], -1
                continue
            inner = here if inner < 0 else inner
            if here == inner and (top, key[1]) in (
                ("metadata", "name"),
                ("spec", "schedule"),
                ("spec", "timeZone"),
            ):
                found[key[1]] = (i + 1, _plain(key[2]))
        name = found.get("name", (0, "a CronJob"))[1]
        if "schedule" not in found:
            problems.append(f"line {mark + 1}: no schedule was found for {name}")
            continue
        number, written = found["schedule"]
        zone = found["timeZone"][1] if "timeZone" in found else None
        if re.match(r"(CRON_)?TZ=", written):
            problems.append(f"line {number}: a time zone inside the schedule is not covered")
        elif "{{" in written + (zone or ""):
            problems.append(f"line {number}: a template; render it first, e.g. with helm template")
        else:
            try:
                # The library of Kubernetes takes "?" for "*" as a day.
                parts = [
                    "*" if part == "?" and i in (2, 4) else part
                    for i, part in enumerate(written.split())
                ]
                jobs.append(Job(number, Schedule.parse(" ".join(parts)), name, zone or None))
            except ScheduleError as error:
                problems.append(f"line {number}: {error}")
    return jobs, problems


# --------------------------------------------------------------------- systemd

SHORT = {
    "hourly": "*-*-* *:00:00", "daily": "*-*-* 00:00:00", "weekly": "Mon *-*-* 00:00:00",
    "monthly": "*-*-01 00:00:00", "yearly": "*-01-01 00:00:00", "annually": "*-01-01 00:00:00",
    "quarterly": "*-01,04,07,10-01 00:00:00", "semiannually": "*-01,07-01 00:00:00",
    "minutely": "*-*-* *:*:00",
}  # fmt: skip


def _values(text: str, first: int, last: int) -> frozenset[int]:
    found: set[int] = set()
    for part in text.split(","):
        shape = re.fullmatch(r"(\*|\d+)(?:\.\.(\d+))?(?:/(\d+))?", part)
        if not shape or (shape[1] == "*" and part != "*"):
            raise ScheduleError(f'"{part}" is not covered')
        low = first if part == "*" else int(shape[1])
        high = last if part == "*" or shape[3] else low
        high, step = int(shape[2] or high), int(shape[3] or 1)
        never_again = shape[3] and not shape[2] and part != "*" and low + step > last
        if not first <= low <= high <= last or not step or never_again:
            raise ScheduleError(f'"{part}" is out of range')
        found.update(range(low, high + 1, step))
    return frozenset(found)


def _as_list(field: str, last: int) -> str:
    """2/12 becomes 02,14; everything with an end of its own stays as it is written."""
    parts = []
    for part in field.split(","):
        step = re.fullmatch(r"(\d+)/(\d+)", part)
        values = range(int(step[1]), last + 1, int(step[2])) if step else None
        parts.append(",".join(f"{n:02}" for n in values) if values else part)
    return ",".join(parts)


def _weekdays(text: str) -> frozenset[int]:
    found: set[int] = set()
    for part in text.lower().split(","):
        ends = [DAYS.get(name[:3], -1) for name in re.split(r"\.\.|-", part)]
        names = re.split(r"\.\.|-", part)
        full = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")
        if len(ends) > 2 or any(n not in full and n not in NAMES_OF_DAYS.split() for n in names):
            raise ScheduleError(f'"{part}" is no day of the week')
        a, b = (e or 7 for e in (ends[0], ends[-1]))  # the week of systemd ends with Sunday
        if a > b:
            raise ScheduleError(f'"{part}" goes backwards')
        found.update(d % 7 for d in range(a, b + 1))
    return frozenset(found)


def calendar(text: str) -> tuple[Schedule, str | None]:
    """The usual forms of OnCalendar=. Seconds, years and "~" are refused, not guessed."""
    words = text.split()
    zone = None
    if len(words) > 1 and re.fullmatch(r"UTC|[A-Z][A-Za-z_]+/[A-Za-z_/+-]+", words[-1]):
        zone = "Etc/UTC" if words[-1] == "UTC" else words[-1]
        words.pop()
    if len(words) == 1:
        words = SHORT.get(words[0].lower(), words[0]).split()
    weekdays, date, time = frozenset(range(7)), "*-*-*", "00:00:00"
    rest = list(words)
    if rest and rest[0][0].isalpha():
        weekdays = _weekdays(rest.pop(0))
    if rest and ":" not in rest[0]:
        date = rest.pop(0)
    if rest:
        time = rest.pop(0)
    parts = date.split("-")
    clock = time.split(":")
    if rest or not words or len(parts) not in (2, 3) or len(clock) not in (2, 3):
        raise ScheduleError(f'"{text}" is not covered')
    if len(parts) == 3 and parts.pop(0) != "*":
        raise ScheduleError(f'"{text}": a year is not covered')
    if len(clock) == 3 and not re.fullmatch(r"0+", clock[2]):
        raise ScheduleError(f'"{text}": seconds are not covered')
    days, hours = _values(parts[1], 1, 31), _values(clock[0], 0, 23)
    steps = [re.fullmatch(r"(\d+)/(\d+)", part) for part in clock[0].split(",")]
    beyond = [int(s[1]) - (int(s[1]) - max(hours) - 1) // int(s[2]) * int(s[2]) for s in steps if s]
    schedule = Schedule(
        text=text.strip(), minutes=_values(clock[1], 0, 59), hours=hours,
        days=days, busybox_days=days, months=_values(parts[0], 1, 12), weekdays=weekdays,
        either_day=False, either_day_strict=False, star=False,
        overflow=min(beyond) - 24 if beyond else None,
        without_steps=text.strip().replace(
            time, ":".join([_as_list(clock[0], 23), _as_list(clock[1], 59), *clock[2:]])
        ),
        endless_minutes=bool(re.search(r"(^|,)\d+/\d+(,|$)", clock[1])),
    )  # fmt: skip
    return schedule, zone


def timer(text: str) -> Found:
    jobs: list[Job] = []
    problems: list[str] = []
    section, unit = "", ""
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line.startswith("["):
            section = line
        name, equals, value = (part.strip() for part in line.partition("="))
        if section != "[Timer]" or not equals or line[:1] in "#;":
            continue
        if name == "Unit":
            unit = value
        if name != "OnCalendar":
            continue
        if not value:  # an empty one forgets those before it
            jobs.clear()
            problems.clear()
            continue
        try:
            schedule, zone = calendar(value)
        except ScheduleError as error:
            problems.append(f"line {number}: {error}")
            continue
        jobs.append(Job(number, schedule, "", zone))
    return [Job(j.number, j.schedule, unit, j.zone) for j in jobs], problems
