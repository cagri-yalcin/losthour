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

*In spring · in autumn.*

### A timer that never starts again

Ask systemd for `OnCalendar=*-*-* 2/12:00`, which means 02:00 and 14:00. On a virtual
machine in Berlin time, with its clock set forward, that timer ran on Saturday 27 March 2027 at 14:00 and **not again**. On
Monday it still had no next time, and the journal said `Infinite loop in calendar calculation`. The same
hours written as `02,14:00` went on as they should. Seen in the same way with systemd
255 (Ubuntu 24.04), 257 (Debian 13), 259 (Ubuntu 26.04) and 262 (Arch Linux).

Where the clocks change at midnight, `*:0/20` did something else with systemd 255: after 23:40 in Cairo the next time
was one in the past, so the job was started 24 more times within 45 seconds, and the journal got 15,525 lines about it.
With the three newer ones this was fine.

It is corrected in v263: that part of its source, compiled on its own, finds the right times, where the same part of v262
gives the error. I have not run a whole v263; no system that I tried has it yet. With an older one, **write hours and
minutes as a list**. LostHour warns of such lines and gives the list; [the page](https://cagri-yalcin.github.io/losthour/#timer) checks one line. [`bench/real_timers.sh`](bench/real_timers.sh) is the
experiment, and [its runs](https://github.com/cagri-yalcin/losthour/actions/workflows/timers.yml) are public.

### Four more things that are easy to miss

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
pip install git+https://github.com/cagri-yalcin/losthour@v0.3.1

losthour -e "30 2 * * *" --zone Europe/Berlin                # one schedule, all schedulers
losthour /etc/crontab --zone America/New_York                # a crontab with cron
crontab -l | losthour - --zone Europe/London --on busybox    # or with another one
losthour deploy/*.yaml --zone Etc/UTC                        # CronJobs of Kubernetes, each in its timeZone
losthour /etc/systemd/system/*.timer --zone Europe/Berlin    # timers of systemd
```

![A crontab in which three lines are lost, doubled or started together](docs/demo.png)

`--on` takes `cron`, `cronie`, `busybox`, `systemd`, `kubernetes` or `apscheduler`; `--from 2027-01-01` looks
from another day on; `--format json` is for other programs.

| Exit code | Meaning |
|---:|---|
| 0 | nothing to do; a job that only moved to the end of the gap counts as fine |
| 1 | a job is lost, runs twice, is started twice at once, pauses, or its timer can stop for good |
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
- **Kubernetes was asked, not run,** and systemd mostly: `systemd-analyze calendar` and the library say when the next
  start is. Real timers were run for the few lines above. What a busy cluster or a sleeping laptop adds is not in it.
- `CRON_TZ` in a crontab is not covered. Neither are, in `OnCalendar=`, seconds, years and `~`. In manifests only the plain
  form is read; a template has to be rendered first. All of these end with exit code 2, never with silence.
- For a line of a timer that is not safe, LostHour says that it may go wrong, not how. In 8,750 random lines, 242 went
  wrong in systemd, and all 242 had the warning. Written as LostHour says, all
  of them went right.
- Not covered: systemd and APScheduler at the research station Troll, whose clocks jump two hours, and timers on Lord
  Howe Island, where they jump half an hour.
- Ubuntu's `busybox crond` 1.36.1 crashed on every crontab with a line such as `@daily`, also without this bench.
- The page looks at one line. How the lines of a crontab delay each other after a change is only in the program.
- It says when a job is started, not whether it harms to run twice. That only you know.

## Türkçe özet

![Aynı anlama gelen iki satır: 2/12:00 cumartesiden sonra bir daha çalışmıyor, 02,14:00 devam ediyor](docs/saatler.png)

Saatlerin ileri ya da geri alındığı gece zamanlanmış işler kaybolabilir ya da iki kez çalışabilir. LostHour,
crontab dosyanızı okuyup hangi satırın ne yapacağını söyler. Kurallar belgelerden alınmadı: gerçek cron
programları sahte bir saatle o geceden geçirildi ve her başlatma dakikası dakikasına karşılaştırıldı. Bazı systemd zamanlayıcıları
ise o geceden sonra bir daha hiç başlamıyor; araç bunları bulup doğru yazımı veriyor. Türkiye'de
saatler 2016'dan beri değişmiyor; araç, saati değişen ülkelerdeki sunucular için.

---

Developed with Claude (AI); every claim above is backed by a test or by a command you can run.
MIT licence.
