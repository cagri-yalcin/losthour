# 🕑 LostHour

[![tests](https://img.shields.io/github/actions/workflow/status/cagri-yalcin/losthour/tests.yml?branch=main&label=tests&logo=github)](https://github.com/cagri-yalcin/losthour/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![license](https://img.shields.io/badge/license-MIT-blue)

**What do your scheduled jobs do in the night in which the clocks change?** The usual answer is that a job
at 02:30 is lost in spring and runs twice in autumn. That depends on the program that starts it and on how the
line is written. So the real programs were sent through such nights and watched.

### **[Try it in the browser](https://cagri-yalcin.github.io/losthour/)**

![The same line, 30 2 * * *, on six schedulers: moved to 03:00 with cron, lost with BusyBox, systemd and Kubernetes, moved to 03:30 with APScheduler; beside it a clock on which the hour from 2 to 3 is missing](site/card.png)

## What was measured

Europe/Berlin, 2027. On 28 March 02:00 becomes 03:00, on 31 October 03:00 becomes 02:00.

| | `30 2 * * *` | `*/30 2 * * *` | `0 2,3 * * *` | `30 * * * *` |
|---|---|---|---|---|
| **cron** (Debian, Ubuntu) and **cronie** (Fedora, RHEL, Arch) | at 03:00 · once | **lost** · **twice** | **two starts at 03:00** · as usual | as usual |
| **BusyBox** crond | **lost** · **twice** | **lost** · **twice** | 02:00 **lost** · **twice** | as usual |
| **systemd** timer | **lost** · once | **lost** · once | 02:00 **lost** · as usual | as usual · **2 hours of silence** |
| **Kubernetes** CronJob | **lost** · **twice** | **lost** · **twice** | 02:00 **lost** · **twice** | as usual |
| **APScheduler** 3 | at 03:30 · **twice** | one of two, at 03:00 · **twice** | 02:00 **lost** · **twice** | as usual |

*In spring · in autumn.* Four things that are easy to miss:

- **cron makes up for `30 2`, but not for `*/30 2`.** A `*` at the beginning of the minute or of the hour
  takes the protection away. Debian's manual says so in half a sentence. The one of cronie promises it to every job
  that comes less often than hourly, and `0 */2 * * *` did not get it: in spring 02:00 was lost.
- **Moving a crontab to Kubernetes or to systemd timers changes what happens in these nights.**
- **On Kubernetes a job can be lost seven hours after the change.** Where the clocks change at midnight
  (Cairo, Beirut, Havana, Santiago), `0 9 30 * *` does not run on 30 April 2027 in Cairo. The search for the
  next day in [robfig/cron](https://github.com/robfig/cron) v3.0.1 steps back over the missing midnight.
- **`*/2` as the day of the month** means the odd days everywhere but in BusyBox, where it means the even ones.

## Use it

```bash
pip install git+https://github.com/cagri-yalcin/losthour@v0.2.0

losthour -e "30 2 * * *" --zone Europe/Berlin                # one schedule, all schedulers
losthour /etc/crontab --zone America/New_York                # a crontab with cron
crontab -l | losthour - --zone Europe/London --on busybox    # or with another one
```

![A crontab in which three lines are lost, doubled or started together](docs/demo.png)

`--on` takes `cron`, `cronie`, `busybox`, `systemd`, `kubernetes` or `apscheduler`; `--from 2027-01-01` looks
from another day on; `--format json` is for other programs.

| Exit code | Meaning |
|---:|---|
| 0 | nothing to do; a job that only moved to the end of the gap counts as fine |
| 1 | a job is lost, runs twice, is started twice at once, or pauses |
| 2 | something could not be read, so nothing is promised |

**What to do about a line:** move it out of the hour that is missing or repeated. The first line of the
answer names that hour; it is not 02:00 everywhere. Or run the machine in UTC, where nothing changes.

## Why you can believe it

`bench/clock.c` is loaded into the **unchanged** daemon. Asking for the time answers from a shared file, and
sleeping moves that time on at once, so 52 hours of cron take a tenth of a second. Every start of a job is
written down.

| Check | Result |
|---|---|
| Random schedules around every change of 12 time zones in two years, each start compared to the minute | 37,459 schedules (1,720 for each daemon), 0 different. One of a later round was: a mistake of the bench, corrected since |
| The same nights with a clock that somebody else wrote (libfaketime, 60 times as fast) | 6 of 6 nights the same |
| A fixed set of 17 schedules in 9 nights, recorded in `tests/real.json` | compared in every test run |
| The page computes on its own in JavaScript | compared with that recording, and with the program on random lines, in every test run |

The rules in `schedulers.py` began as guesses, and the comparison corrected them: that cron starts jobs a second
time when it has much to make up for, that BusyBox counts days differently, and what Kubernetes does at midnight.

```bash
pip install -e ".[dev,bench]" && pytest       # without root
sudo python bench/compare.py 25               # the real programs; needs Linux, gcc, Go and systemd
sudo python bench/second_opinion.py
```

The daemons come from the packages of the distribution, are not installed, and run in a mount namespace of
their own; the crontabs of the machine are not touched.

## Compared with others

Several tools warn about these nights, for example [dstcron](https://github.com/rashedhasan090/dstcron) and
[cronclash](https://github.com/maile456/cronclash). I have not compared them line by line. What is new here is the
bench: the answer for each scheduler comes from that scheduler. That Debian's cron treats lines with `*` in another
way was described before, on the blog of [Healthchecks.io](https://blog.healthchecks.io/).

## Limits

- **Versions:** cron 3.0pl1-184ubuntu2, cronie 1.7.1, BusyBox 1.36.1 (the package of Ubuntu; Alpine builds its own),
  systemd 255, robfig/cron 3.0.1, APScheduler 3.11.4. Others may differ.
- **systemd and Kubernetes were asked, not run.** `systemd-analyze calendar` and the library say when the next
  start is. What a busy cluster or a sleeping laptop adds is not in it.
- `CRON_TZ` in a crontab, Kubernetes manifests and `.timer` files are not read. A line with `CRON_TZ` ends with
  exit code 2. For timers and manifests, use `-e`.
- Not covered: what systemd and APScheduler do at the research station Troll, whose clocks jump two hours.
- Ubuntu's `busybox crond` 1.36.1 crashed on every crontab with a line such as `@daily`, also without this bench.
- The page looks at one line. How the lines of a crontab delay each other after a change is only in the program.
- It says when a job is started, not whether it harms to run twice. That only you know.

## Türkçe özet

Saatlerin ileri ya da geri alındığı gece zamanlanmış işler kaybolabilir ya da iki kez çalışabilir. LostHour,
crontab dosyanızı okuyup hangi satırın ne yapacağını söyler. Kurallar belgelerden alınmadı: gerçek cron
programları sahte bir saatle o geceden geçirildi ve her başlatma dakikası dakikasına karşılaştırıldı. Türkiye'de
saatler 2016'dan beri değişmiyor; araç, saati değişen ülkelerdeki sunucular için.

---

Developed with Claude (AI); every claim above is backed by a test or by a command you can run.
MIT licence.
