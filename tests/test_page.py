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
from losthour.schedule import Schedule
from losthour.schedulers import SCHEDULERS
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


def ask(questions):
    page = (ROOT / "site" / "losthour.js").as_uri()
    done = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, page],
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
    from losthour.schedule import ScheduleError

    with pytest.raises(ScheduleError):
        Schedule.parse(line)
    with pytest.raises(subprocess.CalledProcessError) as refused:
        ask([{"zone": "Europe/Berlin", "at": 1806195600, "line": line}])
    assert "ScheduleError" in refused.value.stderr
