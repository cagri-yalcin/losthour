"""The rules against what the real programs did (recorded by bench/record.py)."""

import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from losthour.clocks import changes
from losthour.schedule import Schedule
from losthour.schedulers import SCHEDULERS

REAL = json.loads((Path(__file__).parent / "real.json").read_text())
SPAN = REAL["hours"] * 3600


@pytest.mark.parametrize("night", REAL["nights"], ids=lambda n: f"{n['zone']}-{n['at']}")
@pytest.mark.parametrize("name", SCHEDULERS)
def test_every_start_is_the_same(name, night):
    (change,) = changes(ZoneInfo(night["zone"]), night["at"] - SPAN, night["at"] + SPAN)
    assert change.at == night["at"]
    start = change.at - SPAN
    for text, real in zip(REAL["lines"], night["minutes"][name], strict=True):
        (runs,) = SCHEDULERS[name].rule([Schedule.parse(text)], change, start, change.at + SPAN)
        said = [(t - change.at) // 60 for t in runs]
        first = -SPAN // 60  # a daemon needs that minute to begin
        assert [t for t in said if t > first] == [t for t in real if t > first], text


def test_the_recording_is_not_empty():
    assert set(REAL["versions"]) == set(SCHEDULERS)
    assert len(REAL["nights"]) == 9
    for night in REAL["nights"]:
        for rows in night["minutes"].values():
            assert len(rows) == len(REAL["lines"]) and sum(map(len, rows)) > 700


def test_the_findings_of_the_readme():
    """Berlin, 28 March 2027: minutes after 02:00 became 03:00."""
    night = next(n for n in REAL["nights"] if n["zone"] == "Europe/Berlin")
    line = REAL["lines"].index

    def around(name, text):
        return [m for m in night["minutes"][name][line(text)] if -60 <= m < 60]

    assert around("cron", "30 2 * * *") == [0]
    assert around("cron", "*/30 2 * * *") == []
    assert around("cron", "0 2,3 * * *") == [0, 0]
    assert around("systemd", "30 2 * * *") == around("kubernetes", "30 2 * * *") == []
    assert around("apscheduler", "30 2 * * *") == [30]
