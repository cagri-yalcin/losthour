#!/bin/bash
# Real timers of a real systemd in the night of 28 March 2027 in Berlin.
#
# This sets the clock and the time zone of the whole machine, so it runs inside a virtual one:
# .github/workflows/timers.yml starts it, and it is thrown away afterwards.
set -euo pipefail
[ "${1:-}" = --really ] || { echo "this changes the clock of the machine; read the file first"; exit 2; }

timedatectl set-ntp false || true
systemctl stop systemd-timesyncd || true
timedatectl set-timezone Europe/Berlin
date -s "2027-03-27 13:59:50" >/dev/null

declare -A timers=(
  [step]="*-*-* 2/12:00" [list]="*-*-* 02,14:00" [night]="*-*-* 02:30" [hourly]="*-*-* *:30"
)
order="step list night hourly"
for name in $order; do
  printf '[Service]\nType=oneshot\nExecStart=/bin/true\n' > "/run/systemd/system/lh-$name.service"
  printf '[Timer]\nOnCalendar=%s\nAccuracySec=1s\n' "${timers[$name]}" > "/run/systemd/system/lh-$name.timer"
done
systemctl daemon-reload
for name in $order; do systemctl start "lh-$name.timer"; done

look() {
  echo "-- $(date '+%a %d %b %H:%M %Z')"
  for name in $order; do
    printf '   %-16s last %-28s next %-28s %s\n' "${timers[$name]}" \
      "$(systemctl show "lh-$name.timer" -p LastTriggerUSec --value)" \
      "$(systemctl show "lh-$name.timer" -p NextElapseUSecRealtime --value)" \
      "$(systemctl show "lh-$name.timer" -p SubState --value)"
  done
}
look
sleep 15; look                                       # 14:00 has passed
for moment in "2027-03-28 01:59:50" "2027-03-28 03:29:50" "2027-03-28 13:59:50" "2027-03-29 01:59:50"; do
  date -s "$moment" >/dev/null; sleep 15; look
done
echo "-- Cairo, where the clocks change at midnight"
timedatectl set-timezone Africa/Cairo
date -s "2027-04-29 23:39:30" >/dev/null
printf '[Service]\nType=oneshot\nExecStart=/bin/sh -c "echo x >> /run/lh-%%N"\n' > /run/systemd/system/lh-minutes.service
cp /run/systemd/system/lh-minutes.service /run/systemd/system/lh-listed.service
printf '[Timer]\nOnCalendar=*:0/20\nAccuracySec=1s\n' > /run/systemd/system/lh-minutes.timer
printf '[Timer]\nOnCalendar=*:00,20,40\nAccuracySec=1s\n' > /run/systemd/system/lh-listed.timer
systemctl daemon-reload
systemctl start lh-minutes.timer lh-listed.timer
cairo() {
  for name in minutes listed; do
    printf '%s  %-8s %4s starts, next %-28s timer %s/%s, service %s\n' "$(date '+%d %b %H:%M:%S')" "$name" \
      "$(cat "/run/lh-lh-$name" 2>/dev/null | wc -l)" \
      "$(systemctl show "lh-$name.timer" -p NextElapseUSecRealtime --value)" \
      "$(systemctl show "lh-$name.timer" -p SubState --value)" \
      "$(systemctl show "lh-$name.timer" -p Result --value)" \
      "$(systemctl show "lh-$name.service" -p Result --value)"
  done
}
cairo; sleep 45; cairo; sleep 30; cairo
date -s "2027-04-29 23:59:50" >/dev/null; sleep 20; cairo
date -s "2027-04-30 09:59:50" >/dev/null; sleep 20; cairo
echo "-- what systemd wrote"
journalctl -b --no-pager -o cat | grep -iE "calendar|lh-.*(next elapse|limit|fail)" | sort | uniq -c | sort -rn | head -20
