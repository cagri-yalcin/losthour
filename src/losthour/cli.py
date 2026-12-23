"""The command line."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import __version__
from .clocks import Change, changes
from .files import Job, read
from .schedule import Schedule, ScheduleError
from .schedulers import SCHEDULERS
from .verdict import USUAL, Verdict, judge

LOOK_AHEAD = timedelta(days=370)
COLOURS = {
    "lost": 31,
    "unsafe": 31,
    "twice": 31,
    "together": 31,
    "pause": 31,
    "moved": 33,
    "usual": 32,
}
TITLES = {
    "lost": "does not run",
    "unsafe": "not safe",
    "twice": "runs twice",
    "together": "runs together",
    "pause": "long pause",
    "moved": "moved",
    "usual": "as usual",
}


class RefusedError(Exception):
    """Nothing can be said."""


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="losthour",
        description="What your scheduled jobs do in the night in which the clocks change.",
        epilog="exit code: 0 nothing to do, 1 a job is lost, doubled or late, 2 not all was read",
    )
    p.add_argument(
        "files",
        nargs="*",
        metavar="FILE",
        help='crontab, .timer file of systemd or manifest with CronJobs; "-" reads the input',
    )
    p.add_argument(
        "-e",
        "--expression",
        metavar="LINE",
        help='one schedule, e.g. "30 2 * * *", on every scheduler',
    )
    p.add_argument("--zone", help="time zone of the machine, e.g. Europe/Berlin")
    p.add_argument(
        "--on", choices=SCHEDULERS, help="which scheduler runs the crontab (default: cron)"
    )
    p.add_argument(
        "--from", dest="start", metavar="YYYY-MM-DD", help="look from this day on (default: today)"
    )
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def printable(text: str) -> str:
    """A crontab may hold anything; the terminal gets to see text only."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def next_changes(zone_name: str, start: str | None) -> list[Change]:
    if not re.fullmatch(r"[A-Za-z][\w+/-]*", zone_name):
        raise RefusedError(f"{printable(zone_name)!r} is no time zone")
    try:
        zone = ZoneInfo(zone_name)
    except (OSError, ValueError, KeyError):
        raise RefusedError(f"there is no time zone {zone_name!r}") from None
    try:
        begin = datetime.fromisoformat(start) if start else datetime.now(timezone.utc)
    except ValueError:
        raise RefusedError(f"{printable(start or '')!r} is no day like 2027-01-31") from None
    begin = begin.astimezone(timezone.utc) if begin.tzinfo else begin.replace(tzinfo=timezone.utc)
    first = int(begin.timestamp()) // 60 * 60
    return changes(zone, first, first + int(LOOK_AHEAD.total_seconds()))


def headline(change: Change) -> str:
    old, new = change.wall(change.before), change.wall(change.after)
    return f"{old:%A} {old.day} {old:%B %Y}, {old:%H:%M} becomes {new:%H:%M}"


def paint(text: str, kind: str) -> str:
    return f"\x1b[{COLOURS[kind]}m{text}\x1b[0m" if sys.stdout.isatty() else text


def show_crontab(jobs: list[Job], results: list[tuple[Change, list[Verdict]]]) -> None:
    for change, verdicts in results:
        print(f"\n{headline(change)}")
        width = max((len(j.schedule.text) for j in jobs), default=0)
        for job, verdict in zip(jobs, verdicts, strict=True):
            if verdict.kind == USUAL:
                continue
            title = paint(f"{TITLES[verdict.kind]:<14}", verdict.kind)
            command = printable(job.command)
            command = command if len(command) <= 34 else command[:33] + "…"
            print(f"  {title}{job.schedule.text:<{width}}  {command:<34}  {verdict}")
        usual = sum(v.kind == USUAL for v in verdicts)
        if usual:
            print(f"  {paint(f'{TITLES[USUAL]:<14}', USUAL)}{usual} of {len(jobs)} lines")


def show_expression(results: dict[str, list[Verdict]], found: list[Change]) -> None:
    for change in found:
        print(headline(change))
    print()
    width = max(len(s.name) for s in SCHEDULERS.values()) + 2
    wide = max(len(str(v)) for row in results.values() for v in row) + 3
    columns = [f"{c.wall(c.before):%d %B}" for c in found]
    print(" " * width + "".join(f"{c:<{wide}}" for c in columns).rstrip())
    for key, verdicts in results.items():
        cells = "".join(paint(f"{v!s:<{wide}}", v.kind) for v in verdicts)
        print(f"{SCHEDULERS[key].name:<{width}}{cells}".rstrip())


def as_json(verdict: Verdict) -> dict[str, object]:
    return {
        "result": verdict.kind,
        "problem": verdict.is_problem,
        "text": str(verdict),
        "wanted": [f"{m:%Y-%m-%dT%H:%M}" for m in verdict.wanted],
        "runs": [f"{m:%Y-%m-%dT%H:%M}" for m in verdict.runs],
    }


def describe(found: list[Change]) -> list[dict[str, object]]:
    return [
        {
            "at": datetime.fromtimestamp(c.at, timezone.utc).isoformat(),
            "forward": c.forward,
            "from": f"{c.first:%Y-%m-%dT%H:%M}",
            "to": f"{c.last:%Y-%m-%dT%H:%M}",
        }
        for c in found
    ]


def no_change(zone: str) -> str:
    return f"The clocks of {zone} do not change in the next {LOOK_AHEAD.days} days."


def run_expression(options: argparse.Namespace) -> int:
    if not options.zone:
        raise RefusedError("name a time zone with --zone")
    try:
        line = Schedule.parse(options.expression)
    except ScheduleError as error:
        raise RefusedError(printable(str(error))) from None
    found = next_changes(options.zone, options.start)
    table = {k: [judge([line], c, s)[0] for c in found] for k, s in SCHEDULERS.items()}
    if options.format == "json":
        answer = {k: [as_json(v) for v in row] for k, row in table.items()}
        shown = {"zone": options.zone, "changes": describe(found), "answer": answer}
        print(json.dumps(shown, indent=2))
    elif found:
        show_expression(table, found)
    else:
        print(no_change(options.zone))
    return 1 if any(v.is_problem for row in table.values() for v in row) else 0


def read_file(name: str) -> str:
    try:
        raw = sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()
    except OSError as error:
        raise RefusedError(f"{printable(name)}: {error.strerror}") from None
    return raw.decode("utf-8", "backslashreplace")


def run_file(name: str, options: argparse.Namespace) -> tuple[dict[str, object], list[str], bool]:
    """The answer for one file, what was not read, and whether a job has a problem."""
    only, jobs, problems = read(read_file(name))
    if only and options.on not in (None, only):
        raise RefusedError(f"{printable(name)} is for {only}, not for {options.on}")
    scheduler = SCHEDULERS[only or options.on or "cron"]
    if not jobs and not problems and only == "systemd":
        if options.format == "text":
            print(f"{printable(name)}: no OnCalendar=, so no clock on the wall matters")
    elif not jobs and not problems:
        problems.append("no job was found")
    groups: dict[str, list[Job]] = {}
    for job in jobs:
        zone = job.zone or options.zone
        if not zone:
            raise RefusedError(
                f"{printable(name)}, line {job.number}: name a time zone with --zone"
            )
        groups.setdefault(zone, []).append(job)
    bad = False
    zones: list[dict[str, object]] = []
    for zone, members in groups.items():
        found = next_changes(zone, options.start)
        # Lines of a crontab can delay each other, so they are judged together.
        results = [(c, judge([j.schedule for j in members], c, scheduler)) for c in found]
        bad = bad or any(v.is_problem for _, row in results for v in row)
        answer = [
            {
                "line": j.number,
                "schedule": j.schedule.text,
                "command": j.command,
                "changes": [as_json(row[i]) for _, row in results],
            }
            for i, j in enumerate(members)
        ]
        zones.append({"zone": zone, "changes": describe(found), "answer": answer})
        if options.format == "text":
            print(f"{zone}, {scheduler.name}")
            if found:
                show_crontab(members, results)
            else:
                print(no_change(zone))
            print()
    return {"file": name, "scheduler": scheduler.key, "zones": zones}, problems, bad


def run(options: argparse.Namespace) -> int:
    if bool(options.files) == (options.expression is not None):
        raise RefusedError("name a file, or one schedule with --expression")
    if options.expression is not None:
        return run_expression(options)
    reports, not_read, bad = [], [], False
    for name in options.files:
        if options.format == "text" and len(options.files) > 1:
            print(f"== {printable(name)}")
        report, problems, has_problem = run_file(name, options)
        reports.append(report | {"not_read": problems})
        not_read += [f"{name}: {p}" for p in problems]
        bad = bad or has_problem
    if options.format == "json":
        print(json.dumps({"files": reports}, indent=2))
    for problem in not_read:
        print(f"losthour: {printable(problem)}", file=sys.stderr)
    return 2 if not_read else int(bad)


def main(arguments: list[str] | None = None) -> int:
    options = parser().parse_args(arguments)
    try:
        return run(options)
    except RefusedError as error:
        print(f"losthour: {error}", file=sys.stderr)
        return 2
