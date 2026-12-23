"""Runs the real, unchanged cron daemons through any stretch of time in any time zone.

Needs root, because a cron daemon does: it is started in a mount namespace of its own, so
the crontabs of this machine are neither read nor touched.
"""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
PROGRAMS = BUILD / "programs"
CLOCK = struct.Struct("llixxxx")

DAEMONS = {
    "cron": ["cron/usr/sbin/cron", "-f"],
    "cronie": ["cronie/usr/sbin/crond", "-n"],
    "busybox": ["busybox/usr/bin/busybox", "crond", "-f"],
}
PACKAGES = {"cron": "cron", "cronie": "cronie", "busybox": "busybox", "libfaketime": "libfaketime"}

# Everything a daemon reads is replaced for it alone; PAM lets the jobs through.
INSIDE = """
set -e
mount --make-rprivate /
for d in /var/spool/cron /etc/cron.d /run; do mkdir -p $d; mount -t tmpfs tmpfs $d; done
mkdir -p /var/spool/cron/crontabs /etc/pam.d; touch /etc/crontab
mount --bind "$1/pam.d" /etc/pam.d
mount --bind "$1/empty" /etc/crontab
cp "$1/system" /etc/cron.d/losthour; chmod 600 /etc/cron.d/losthour
cp "$1/user" /var/spool/cron/crontabs/root; chmod 600 /var/spool/cron/crontabs/root
shift
exec "$@"
"""


def build() -> None:
    """Compiles the clock and unpacks the packages of the distribution; installs nothing."""
    PROGRAMS.mkdir(parents=True, exist_ok=True)
    flags = ["gcc", "-O2", "-Wall", "-Wextra", "-Werror"]
    subprocess.run(
        [*flags, "-shared", "-fPIC", "-o", BUILD / "clock.so", HERE / "clock.c", "-ldl"], check=True
    )
    subprocess.run([*flags, "-o", BUILD / "stamp", HERE / "stamp.c"], check=True)
    for name, package in PACKAGES.items():
        if (PROGRAMS / name).exists():
            continue
        with tempfile.TemporaryDirectory() as temp:
            os.chmod(temp, 0o755)
            subprocess.run(
                ["apt-get", "download", "-q", package],
                cwd=temp,
                check=True,
                stdout=subprocess.DEVNULL,
            )
            deb = next(Path(temp).glob("*.deb"))
            subprocess.run(["dpkg-deb", "-x", deb, PROGRAMS / name], check=True)
            (PROGRAMS / name / "version").write_text(deb.name.split("_")[1].replace("%3a", ":"))


def version(name: str) -> str:
    return (PROGRAMS / name / "version").read_text()


def prepare(folder: Path, name: str, schedules: list[str], jobs: list[str]) -> None:
    (folder / "pam.d").mkdir()
    for service in ("cron", "crond", "other"):
        rules = "".join(
            f"{kind} required pam_permit.so\n" for kind in ("auth", "account", "session")
        )
        (folder / "pam.d" / service).write_text(rules)
    (folder / "empty").touch()
    lines = list(zip(schedules, jobs, strict=True))
    # busybox reads the crontab of the user, the others the one of the system.
    user = "".join(f"{schedule} {job}\n" for schedule, job in lines)
    system = "".join(f"{schedule} root {job}\n" for schedule, job in lines)
    (folder / "user").write_text(user if name == "busybox" else "")
    (folder / "system").write_text("" if name == "busybox" else system)


def command(folder: Path, name: str, settings: list[str]) -> list[str]:
    program, *options = DAEMONS[name]
    daemon = ["env", "-i", "PATH=/usr/bin:/bin", *settings, str(PROGRAMS / program), *options]
    return ["unshare", "--mount", "sh", "-c", INSIDE, "sh", str(folder), *daemon]


def run(name: str, schedules: list[str], zone: str, start: int, end: int) -> list[list[int]]:
    """For every schedule, the moments (Unix time) at which the daemon started its job."""
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        clock, log = folder / "clock", folder / "log"
        clock.write_bytes(CLOCK.pack(start, end, 0))
        log.touch()
        prepare(
            folder,
            name,
            schedules,
            [f"{BUILD / 'stamp'} {clock} {log} {i}" for i in range(len(schedules))],
        )
        settings = [f"TZ={zone}", f"LOSTHOUR_CLOCK={clock}", f"LD_PRELOAD={BUILD / 'clock.so'}"]
        done = subprocess.run(
            command(folder, name, settings), capture_output=True, text=True, timeout=600
        )
        if done.returncode or done.stderr.strip():
            raise RuntimeError(f"{name}: {done.returncode}: {done.stderr[-600:]}")
        times: list[list[int]] = [[] for _ in schedules]
        for line in log.read_text().splitlines():
            number, moment = line.split()
            times[int(number)].append(int(moment))
        return times
