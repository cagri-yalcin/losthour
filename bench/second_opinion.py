"""Is the clock of this bench to be trusted? The same night with one that somebody else wrote.

libfaketime does not jump over the waiting; it lets time pass 60 times as fast. So this takes
about two minutes, and only the minutes around the change are looked at.

    sudo python bench/second_opinion.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import daemons

ZONE = "Europe/Berlin"
SPEED = 60
LINES = ["30 2 * * *", "*/30 2 * * *", "0 2,3 * * *", "0 */2 * * *", "* * * * *"]
NIGHTS = {
    "forward": (datetime(2027, 3, 28, 1, 57), 12),
    "back": (datetime(2027, 10, 31, 1, 57), 97),
}
FAKETIME = "/usr/lib/x86_64-linux-gnu/faketime/libfaketime.so.1"


def slowly(name: str, start: int, minutes: int) -> list[list[int]]:
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        log = folder / "log"
        log.touch()
        # The jobs write the real time, and it is translated here.
        jobs = [
            f"env -i /bin/sh -c 'echo {i} $(date +\\%s.\\%N) >> {log}'" for i in range(len(LINES))
        ]
        daemons.prepare(folder, name, LINES, jobs)
        library = daemons.PROGRAMS / "libfaketime" / FAKETIME[1:]
        began = datetime.fromtimestamp(start, ZoneInfo(ZONE)).strftime("%Y-%m-%d %H:%M:%S")
        settings = [f"TZ={ZONE}", f"LD_PRELOAD={library}", f"FAKETIME=@{began} x{SPEED}"]
        real = time.time()
        process = subprocess.Popen(
            daemons.command(folder, name, settings), stderr=subprocess.DEVNULL
        )
        time.sleep(minutes * 60 / SPEED)
        process.kill()
        process.wait()
        times: list[list[int]] = [[] for _ in LINES]
        for line in log.read_text().splitlines():
            number, moment = line.split()
            passed = (float(moment) - real) * SPEED
            times[int(number)].append(int(start + passed + 10) // 60 * 60)
        return times


def main() -> int:
    daemons.build()
    wrong = 0
    tries = [(night, name) for night in NIGHTS for name in daemons.DAEMONS]

    def start(night: str) -> int:
        return int(NIGHTS[night][0].replace(tzinfo=ZoneInfo(ZONE)).timestamp())

    with ThreadPoolExecutor(len(tries)) as pool:
        results = list(pool.map(lambda t: slowly(t[1], start(t[0]), NIGHTS[t[0]][1]), tries))
    for (night, name), slow in zip(tries, results, strict=True):
        seen = max(slow[-1])  # the last whole minute that was reached
        fast = daemons.run(name, LINES, ZONE, start(night), seen + 60)
        same = slow == [[t // 60 * 60 for t in row] for row in fast]
        wrong += not same
        result = "the same" if same else "DIFFERENT"
        print(f"{night:8} {name:8} {sum(map(len, slow)):4} starts, {result}")
        if not same:
            print("   ", slow, "\n   ", fast)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
