"""The page computes on its own; here its answers are compared with those of the program."""

import json
import random
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from losthour.clocks import changes
from losthour.files import calendar
from losthour.schedule import Schedule, ScheduleError
from losthour.schedulers import SCHEDULERS, is_unsafe
from losthour.verdict import judge

ROOT = Path(__file__).parent.parent
REAL = json.loads((ROOT / "tests" / "real.json").read_text())
SCRIPT = """
import { readFileSync } from "node:fs";
const page = await import(process.argv[1]);
const answers = JSON.parse(readFileSync(0, "utf8")).map(({ zone, at, line }) => {
  const [change] = page.changes(zone, at - 90000, at + 90000);
  return [change.at, page.SCHEDULERS.map((s) => {
    const { kind, text, runs } = page.judge(page.parse(line), change, s);
    return [s.key, kind, text, runs];
  })];
});
console.log(JSON.stringify(answers));
"""

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node")


def ask(questions, script=SCRIPT):
    page = (ROOT / "site" / "losthour.js").as_uri()
    done = subprocess.run(
        ["node", "--input-type=module", "-e", script, page],
        input=json.dumps(questions),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(done.stdout)


def test_the_page_says_what_the_real_programs_did():
    nights = REAL["nights"]
    questions = [
        {"zone": n["zone"], "at": n["at"], "line": line} for n in nights for line in REAL["lines"]
    ]
    answers = iter(ask(questions))
    for night in nights:
        for i, line in enumerate(REAL["lines"]):
            at, rows = next(answers)
            assert at == night["at"]
            for key, _, _, runs in rows:
                real = night["minutes"][key][i]
                first = -REAL["hours"] * 60  # a daemon needs that minute to begin
                said = [(t - at) // 60 for t in runs]
                assert [t for t in said if t > first] == [t for t in real if t > first], (key, line)


TIMER = """
import { readFileSync } from "node:fs";
const page = await import(process.argv[1]);
const timer = await import(process.argv[1].replace("losthour.js", "timer.js"));
console.log(JSON.stringify(JSON.parse(readFileSync(0, "utf8")).map(({ zone, at, line }) => {
  const [change] = page.changes(zone, at - 90000, at + 90000);
  try {
    const calendar = timer.readCalendar(line);
    return [timer.isUnsafe(calendar, change), calendar.withoutSteps, calendar.zone];
  } catch (error) {
    if (error instanceof page.ScheduleError) return "refused";
    throw error;
  }
})));
"""


def test_the_timers_of_the_page():
    rng = random.Random()
    begin = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
    weeks = ["", "", "", "Sat ", "Sun..Mon ", "Mon..Fri ", "sunday,Sat ", "Fr "]
    dates = ["", "", "*-*-* ", "*-*-1/2 ", "3-* ", "*-10,3-20..31 ", "2027-*-* ", "*-*-0 "]
    clocks = ["2/12", "0/12", "3/12", "1/3", "02,14", "*", "4,5/12", "1..9/2", "22/3", "x", "0/1"]
    ends = [":00", ":0/20", ":05/25:00", ":0/20:30", ":60", "", ":50/20", ":*", ":10..40/10"]
    zones = ["", "", "", " UTC", " Europe/Rome", " Foo"]
    asked, wanted = [], []
    for zone in ["Europe/Berlin", "Africa/Cairo", "America/New_York", "Asia/Beirut"]:
        for change in changes(ZoneInfo(zone), begin, begin + 2 * 365 * 86400):
            for _ in range(200):
                line = "".join(rng.choice(x) for x in (weeks, dates, clocks, ends, zones))
                asked.append({"zone": zone, "at": change.at, "line": line})
                try:
                    schedule, own = calendar(line)
                except ScheduleError:
                    wanted.append("refused")
                    continue
                wanted.append([is_unsafe(schedule, change), schedule.without_steps, own])
    for question, said, want in zip(asked, ask(asked, TIMER), wanted, strict=True):
        assert said == want, question
    assert sum(w != "refused" and w[0] for w in wanted) > 20


def random_line(rng, change):
    near = [change.first.hour, change.last.hour, (change.first.hour - 1) % 24, rng.randrange(24)]
    a, b = sorted(rng.sample(range(60), 2))
    h = rng.choice(near)
    minute = rng.choice(["*", "0", "30", f"{a}", f"{a},{b}", f"{a}-{b}", f"*/{rng.randint(2, 45)}"])
    hour = rng.choice(["*", f"{h}", f"{h}", f"{h},{near[3]}", f"*/{rng.randint(1, 9)}", f"0-{h}"])
    day = rng.choice(["*"] * 4 + [f"{change.first.day}", "*/2", "1-15"])
    weekday = rng.choice(["*"] * 4 + ["0", "7", "sat", "1-5"])
    return f"{minute} {hour} {day} {rng.choice(['*', '*', '*/2'])} {weekday}"


def test_the_page_and_the_program_agree_on_random_lines():
    rng = random.Random()
    begin = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())
    zones = ["Europe/Berlin", "Africa/Cairo", "Australia/Lord_Howe", "America/St_Johns"]
    asked, expected = [], []
    for zone in [*zones, "America/Santiago", "Antarctica/Troll"]:
        for change in changes(ZoneInfo(zone), begin, begin + 2 * 365 * 86400):
            for _ in range(12):
                line = random_line(rng, change)
                rows = []
                for key, scheduler in SCHEDULERS.items():
                    (verdict,) = judge([Schedule.parse(line)], change, scheduler)
                    rows.append([key, verdict.kind, str(verdict)])
                asked.append({"zone": zone, "at": change.at, "line": line})
                expected.append(rows)
    for question, said, wanted in zip(asked, ask(asked), expected, strict=True):
        assert said[0] == question["at"]
        assert [row[:3] for row in said[1]] == wanted, question


@pytest.mark.parametrize(
    "line",
    ["61 2 * * *", "30 2 * *", "5/10 * * * *", "5-1 * * * *", "a * * * *", "*/0 * * * *", ""],
)
def test_the_page_refuses_what_the_program_refuses(line):
    with pytest.raises(ScheduleError):
        Schedule.parse(line)
    with pytest.raises(subprocess.CalledProcessError) as refused:
        ask([{"zone": "Europe/Berlin", "at": 1806195600, "line": line}])
    assert "ScheduleError" in refused.value.stderr
