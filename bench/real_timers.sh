#!/bin/bash
# Real timers of a real systemd in the night of 28 March 2027 in Berlin.
#
# This sets the clock and the time zone of the whole machine. Only for a machine that is thrown
# away afterwards, such as a runner of GitHub:   sudo bash bench/real_timers.sh --really
set -euo pipefail
[ "${1:-}" = --really ] || { echo "this changes the clock of the machine; read the file first"; exit 2; }

now=$(date +%s) began=$SECONDS
zone=$(timedatectl show -p Timezone --value)
restore() { timedatectl set-timezone "$zone" || true; date -s "@$((now + SECONDS - began))" >/dev/null; }
trap restore EXIT
timedatectl set-ntp false 2>/dev/null || true
systemctl stop systemd-timesyncd chrony chronyd 2>/dev/null || true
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
echo "-- what systemd wrote"
journalctl -b --no-pager -o cat | grep -iE "calendar|lh-.*next elapse" | sort | uniq -c | head
