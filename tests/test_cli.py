import json
from pathlib import Path

import pytest

from losthour.cli import main

EXAMPLE = str(Path(__file__).parent.parent / "examples" / "crontab")
BERLIN = ["--zone", "Europe/Berlin", "--from", "2027-01-01"]


def answer(capsys, *arguments):
    code = main([*arguments])
    out, err = capsys.readouterr()
    return code, out, err


def results(capsys, line, zone, start="2027-01-01"):
    _, out, _ = answer(capsys, "-e", line, "--zone", zone, "--from", start, "--format", "json")
    return {k: [v["result"] for v in row] for k, row in json.loads(out)["answer"].items()}


def test_the_example(capsys):
    code, out, err = answer(capsys, EXAMPLE, *BERLIN)
    assert code == 1 and err == ""
    spring, autumn = out.strip().split("\n\n")[1:]
    assert spring.startswith("Sunday 28 March 2027, 02:00 becomes 03:00")
    assert "moved         30 2 * * *" in spring and "02:30 runs at 03:00" in spring
    assert "02:00, 02:20, 02:40 do not run" in spring
    assert "started 2 times at 03:00" in spring
    assert "3 of 7 lines" in spring
    assert autumn.startswith("Sunday 31 October 2027, 03:00 becomes 02:00")
    assert "02:00, 02:20, 02:40 run twice" in autumn and "5 of 7 lines" in autumn


def test_the_same_line_everywhere(capsys):
    assert results(capsys, "30 2 * * *", "Europe/Berlin") == {
        "cron": ["moved", "usual"],
        "cronie": ["moved", "usual"],
        "busybox": ["lost", "twice"],
        "systemd": ["lost", "usual"],
        "kubernetes": ["lost", "twice"],
        "apscheduler": ["moved", "twice"],
    }


def test_an_hourly_job_pauses_only_with_systemd(capsys):
    found = results(capsys, "30 * * * *", "Europe/Berlin")
    assert found.pop("systemd") == ["usual", "pause"]
    assert set(map(tuple, found.values())) == {("usual", "usual")}


def test_a_monthly_job_far_from_the_change_is_lost_on_kubernetes(capsys):
    found = results(capsys, "0 9 30 * *", "Africa/Cairo", "2027-04-01")
    assert found.pop("kubernetes")[0] == "lost"
    assert {row[0] for row in found.values()} == {"usual"}


def test_far_from_the_change_nothing_happens(capsys):
    code, out, _ = answer(capsys, "-e", "0 12 * * *", *BERLIN)
    assert code == 0 and "run" not in out.split("\n", 3)[3].replace("runs at", "")


def test_a_zone_without_changes(capsys):
    code, out, _ = answer(capsys, EXAMPLE, "--zone", "Europe/Istanbul", "--from", "2027-01-01")
    assert code == 0 and "do not change" in out


def test_what_cannot_be_read_is_never_fine(capsys, tmp_path):
    file = tmp_path / "crontab"
    file.write_text("CRON_TZ=UTC\n0 12 * * * a\n61 2 * * * b\n5/10 * * * * c\n@reboot d\nX = 1\n")
    code, _, err = answer(capsys, str(file), *BERLIN)
    assert code == 2
    assert "line 1: CRON_TZ is not covered" in err
    assert "line 3: the minute is 61" in err and "line 4" in err and "line 5" not in err


def test_nothing_but_comments(capsys, tmp_path):
    (tmp_path / "c").write_text("# nothing\n")
    assert answer(capsys, str(tmp_path / "c"), *BERLIN)[0] == 2


@pytest.mark.parametrize(
    "arguments",
    [
        ["-e", "30 2 * * *", "--zone", "Mars/Base"],
        ["-e", "30 2 * * *", "--zone", "../../etc/passwd"],
        ["-e", "30 2 * *", *BERLIN],
        ["-e", "a 2 * * *", *BERLIN],
        ["-e", "5-1 2 * * *", *BERLIN],
        ["-e", "*/0 2 * * *", *BERLIN],
        ["-e", "\u0663 2 * * *", *BERLIN],
        ["/no/such/file", *BERLIN],
        [*BERLIN],
        [EXAMPLE, "-e", "30 2 * * *", *BERLIN],
        ["-e", "30 2 * * *", "--zone", "Europe/Berlin", "--from", "tomorrow"],
    ],
)
def test_mistakes(capsys, arguments):
    code, out, err = answer(capsys, *arguments)
    assert code == 2 and out == "" and err.startswith("losthour: ")


def test_a_crontab_cannot_drive_the_terminal(capsys, tmp_path):
    (tmp_path / "c").write_bytes(b"30 2 * * * echo \x1b[2J\xff\n\x1b[2J 2 * * * x\n")
    _, out, err = answer(capsys, str(tmp_path / "c"), *BERLIN)
    assert "\x1b" not in out + err and "\\x1b[2J\\xff" in out


def test_json(capsys):
    code, out, _ = answer(capsys, EXAMPLE, *BERLIN, "--format", "json")
    found = json.loads(out)["files"][0]["zones"][0]
    assert code == 1 and [c["forward"] for c in found["changes"]] == [True, False]
    first = found["answer"][0]
    assert first["line"] == 4 and first["changes"][0]["runs"] == ["2027-03-28T03:00"]
    assert first["changes"][0]["problem"] is False


def test_names_of_months_days_and_times(capsys):
    a = results(capsys, "30 2 * MAR sun", "Europe/Berlin")
    assert a == {
        k: [v[0], "usual"] for k, v in results(capsys, "30 2 * 3 0", "Europe/Berlin").items()
    }
    assert results(capsys, "@daily", "America/Havana") == results(
        capsys, "0 0 * * *", "America/Havana"
    )


def test_many_jobs_to_make_up_for_start_others_twice(capsys, tmp_path):
    """cron waits 10 seconds after every minute that it makes up for."""
    busy = tmp_path / "busy"
    busy.write_text("*/2 3 * * * other\n52-59 2 * * * many\n")
    _, out, _ = answer(capsys, str(busy), *BERLIN, "--format", "json")
    assert json.loads(out)["files"][0]["zones"][0]["answer"][0]["changes"][0]["result"] == "twice"
    busy.write_text("*/2 3 * * * other\n")
    _, out, _ = answer(capsys, str(busy), *BERLIN, "--format", "json")
    assert json.loads(out)["files"][0]["zones"][0]["answer"][0]["changes"][0]["result"] == "usual"


EXAMPLES = Path(EXAMPLE).parent


def test_a_manifest_names_its_own_zones(capsys):
    code, out, err = answer(capsys, str(EXAMPLES / "cronjobs.yaml"), "--from", "2027-01-01")
    assert code == 1 and err == ""
    berlin, cairo = out.split("Africa/Cairo, Kubernetes CronJob")
    assert "send-invoices" in berlin and "02:30 does not run" in berlin
    assert "monthly-report" in cairo and "09:00 does not run" in cairo


def test_a_timer(capsys):
    code, out, _ = answer(capsys, str(EXAMPLES / "backup.timer"), *BERLIN)
    assert code == 1 and "Europe/Berlin, systemd timer" in out
    assert "backup.service" in out and "02:30 does not run" in out


def timer(capsys, tmp_path, calendar, zone="Europe/Berlin"):
    (tmp_path / "x.timer").write_text(f"[Timer]\nOnCalendar={calendar}\n")
    code, out, err = answer(
        capsys, str(tmp_path / "x.timer"), "--zone", zone, "--from", "2027-01-01"
    )
    return code, out + err


def test_a_step_without_an_end_can_kill_a_timer(capsys, tmp_path):
    """bench/real_timers.sh: 2/12 never ran again, 02,14 went on."""
    assert "can stop for good; write 02,14:00 instead" in timer(capsys, tmp_path, "2/12:00")[1]
    assert "can stop" not in timer(capsys, tmp_path, "02,14:00")[1]
    assert "write *:00,20,40 instead" in timer(capsys, tmp_path, "*:0/20", "Africa/Cairo")[1]
    text = timer(capsys, tmp_path, "Fri..Sun *-*-1/2 0..4,3/12:05/25:00")[1]
    assert "write Fri..Sun *-*-1/2 0..4,03,15:05,30,55:00 instead" in text
    assert "can stop" not in timer(capsys, tmp_path, "*:0/20")[1]
    assert "can stop" not in timer(capsys, tmp_path, "Wed 2/12:00")[1]


@pytest.mark.parametrize(
    "calendar",
    ["2027-*-* 02:00", "*:*:0/10", "*-*~1 02:00", "22/3:00", "Foo 02:00", "Sun..Mon 02:00", "2:61"],
)
def test_calendars_that_are_not_read(capsys, tmp_path, calendar):
    code, text = timer(capsys, tmp_path, calendar)
    assert code == 2 and "line 2" in text


def test_a_timer_that_counts_elapsed_time(capsys, tmp_path):
    (tmp_path / "x.timer").write_text("[Timer]\nOnBootSec=5min\nOnCalendar=\n")
    code, out, err = answer(capsys, str(tmp_path / "x.timer"), *BERLIN)
    assert code == 0 and "no OnCalendar=" in out and err == ""


def test_an_empty_oncalendar_forgets_the_others(capsys, tmp_path):
    assert timer(capsys, tmp_path, "02:30\nOnCalendar=\nOnCalendar=12:00")[0] == 0


MANIFEST = """apiVersion: v1
kind: List
items:
  - spec:
      jobTemplate:
        metadata:
          name: not-this
      schedule: '30 2 * * ?'  # why not
    kind: CronJob
    metadata:
      labels:
        name: nor-this
      name: "first"
  - kind: Deployment
    metadata: {name: other}
    spec:
      schedule: "nonsense"
  - apiVersion: batch/v1
    kind: CronJob
    metadata:
      name: second
    spec:
      schedule: "{{ .Values.schedule }}"
  - kind: CronJob
    metadata:
      name: third
    spec:
      timeZone: Etc/UTC
      schedule: 0 3 * * *
"""


def test_a_list_of_jobs_in_any_order(capsys, tmp_path):
    (tmp_path / "m.yaml").write_text(MANIFEST)
    code, out, err = answer(capsys, str(tmp_path / "m.yaml"), *BERLIN, "--format", "json")
    zones = json.loads(out)["files"][0]["zones"]
    named = [(z["zone"], j["command"], j["schedule"]) for z in zones for j in z["answer"]]
    assert named == [("Europe/Berlin", "first", "30 2 * * *"), ("Etc/UTC", "third", "0 3 * * *")]
    assert code == 2 and "a template" in err


def test_files_that_need_an_answer_first(capsys):
    code, _, err = answer(capsys, EXAMPLE)
    assert code == 2 and "--zone" in err
    code, _, err = answer(capsys, str(EXAMPLES / "backup.timer"), *BERLIN, "--on", "cron")
    assert code == 2 and "is for systemd" in err


def test_several_files(capsys):
    code, out, _ = answer(capsys, EXAMPLE, str(EXAMPLES / "backup.timer"), *BERLIN)
    assert code == 1 and out.count("== ") == 2
