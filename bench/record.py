"""Writes down what the real programs did, so that the tests can run without root.

sudo python bench/record.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "src")]

import daemons
import libraries

from losthour.clocks import changes

HOURS = 26
ZONES = [
    "Europe/Berlin",
    "America/New_York",
    "Africa/Cairo",
    "America/Havana",
    "Australia/Lord_Howe",
]
LINES = [
    "30 2 * * *",
    "*/30 2 * * *",
    "0 2,3 * * *",
    "0 */2 * * *",
    "30 * * * *",
    "*/5 * * * *",
    "15 2-4 * * *",
    "0-26 2 * * *",
    "* 3 * * *",
    "0 0 * * *",
    "30 0 * * *",
    "0 9 * * *",
    "0 9 30 * *",
    "0 9 * * 0",
    "30 1 * * 0",
    "0 9 */2 * *",
    "45 23 * * *",
]


def main() -> None:
    daemons.build()
    libraries.build()
    begin = int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp())
    nights = []
    for zone in ZONES:
        for change in changes(ZoneInfo(zone), begin, begin + 365 * 86400):
            start, end = change.at - HOURS * 3600, change.at + HOURS * 3600
            answers = {}
            for name in daemons.DAEMONS:
                # One at a time: here the lines are not to influence each other.
                rows = [daemons.run(name, [line], zone, start, end)[0] for line in LINES]
                answers[name] = rows
            for name, ask in libraries.LIBRARIES.items():
                answers[name] = ask(LINES, zone, start, end)
            short = {
                name: [[(t - t % 60 - change.at) // 60 for t in row] for row in rows]
                for name, rows in answers.items()
            }
            nights.append({"zone": zone, "at": change.at, "minutes": short})
            print(zone, change.first, flush=True)
    versions = {name: daemons.version(name) for name in daemons.DAEMONS} | libraries.versions()
    found = {"versions": versions, "hours": HOURS, "lines": LINES, "nights": nights}
    (HERE.parent / "tests" / "real.json").write_text(
        json.dumps(found, separators=(",", ":")) + "\n"
    )


if __name__ == "__main__":
    main()
