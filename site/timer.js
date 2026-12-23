// OnCalendar= of systemd, as src/losthour/files.py reads it. tests/test_page.py compares the two.

import { ScheduleError } from "./losthour.js";

const HOUR = 3600;
const DAY = 86400;
const DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
const SHORT = {
  hourly: "*-*-* *:00:00", daily: "*-*-* 00:00:00", weekly: "Mon *-*-* 00:00:00",
  monthly: "*-*-01 00:00:00", yearly: "*-01-01 00:00:00", annually: "*-01-01 00:00:00",
  quarterly: "*-01,04,07,10-01 00:00:00", semiannually: "*-01,07-01 00:00:00",
  minutely: "*-*-* *:*:00",
};
const STEP = /^(\d+)\/(\d+)$/;

function values(text, first, last) {
  const found = new Set();
  for (const part of text.split(",")) {
    const shape = /^(\*|\d+)(?:\.\.(\d+))?(?:\/(\d+))?$/.exec(part);
    if (!shape || (shape[1] === "*" && part !== "*")) throw new ScheduleError(`"${part}" is not covered`);
    const low = part === "*" ? first : Number(shape[1]);
    const high = shape[2] ? Number(shape[2]) : part === "*" || shape[3] ? last : low;
    const step = shape[3] ? Number(shape[3]) : 1;
    const neverAgain = STEP.test(part) && low + step > last;
    if (low < first || high < low || high > last || !step || neverAgain) {
      throw new ScheduleError(`"${part}" is out of range`);
    }
    for (let n = low; n <= high; n += step) found.add(n);
  }
  return found;
}

function weekdays(text) {
  const found = new Set();
  for (const part of text.toLowerCase().split(",")) {
    const ends = part.split(/\.\.|-/).map((name) => DAYS.findIndex((d) => name === d || name === d.slice(0, 3)));
    if (ends.length > 2 || ends.includes(-1)) throw new ScheduleError(`"${part}" is no day of the week`);
    const [a, b] = [ends[0] || 7, ends.at(-1) || 7]; // the week of systemd ends with Sunday
    if (a > b) throw new ScheduleError(`"${part}" goes backwards`);
    for (let d = a; d <= b; d += 1) found.add(d % 7);
  }
  return found;
}

function asList(field, last) {
  return field.split(",").map((part) => {
    const step = STEP.exec(part);
    if (!step) return part;
    const all = [];
    for (let n = Number(step[1]); n <= last; n += Number(step[2])) all.push(String(n).padStart(2, "0"));
    return all.join(",");
  }).join(",");
}

export function readCalendar(text) {
  const line = text.trim().replace(/^OnCalendar\s*=\s*/, "");
  let words = line.split(/\s+/).filter(Boolean);
  let zone = null;
  if (words.length > 1 && /^(UTC|[A-Z][A-Za-z_]+\/[A-Za-z_/+-]+)$/.test(words.at(-1))) {
    zone = words.pop();
    if (zone === "UTC") zone = "Etc/UTC";
  }
  if (words.length === 1) words = (SHORT[words[0].toLowerCase()] || words[0]).split(" ");
  const refuse = (why = "") => { throw new ScheduleError(`"${line}"${why || " is not covered"}`); };
  if (!words.length) throw new ScheduleError("write what stands behind OnCalendar=, such as 2/12:00");
  let days = new Set([0, 1, 2, 3, 4, 5, 6]);
  let [date, time] = ["*-*-*", "00:00:00"];
  if (/^\p{L}/u.test(words[0])) days = weekdays(words.shift());
  if (words.length && !words[0].includes(":")) date = words.shift();
  if (words.length) time = words.shift();
  const parts = date.split("-");
  const clock = time.split(":");
  if (words.length || ![2, 3].includes(parts.length) || ![2, 3].includes(clock.length)) refuse();
  if (parts.length === 3 && parts.shift() !== "*") refuse(": a year is not covered");
  if (clock.length === 3 && !/^0+$/.test(clock[2])) refuse(": seconds are not covered");
  const hours = values(clock[0], 0, 23);
  const top = Math.max(...hours);
  const beyond = clock[0].split(",").map((part) => STEP.exec(part)).filter(Boolean)
    .map(([, a, n]) => Number(a) + Math.ceil((top + 1 - a) / n) * n - 24);
  return {
    zone, weekdays: days, hours, minutes: values(clock[1], 0, 59),
    days: values(parts[1], 1, 31), months: values(parts[0], 1, 12),
    overflow: beyond.length ? Math.min(...beyond) : null,
    endlessMinutes: clock[1].split(",").some((part) => STEP.test(part)),
    withoutSteps: line.replace(time, () => [asList(clock[0], 23), asList(clock[1], 59), ...clock.slice(2)].join(":")),
  };
}

// The same question as is_unsafe() in src/losthour/schedulers.py; the reasons are told there.
export function isUnsafe(calendar, change) {
  const midnight = Math.floor(change.first / DAY) * DAY;
  const before = new Date((change.first - DAY) * 1000);
  const fits = calendar.months.has(before.getUTCMonth() + 1) && calendar.days.has(before.getUTCDate()) &&
    calendar.weekdays.has(before.getUTCDay());
  if (!fits) return false;
  if (calendar.endlessMinutes && calendar.hours.has(23) && change.first - midnight < HOUR) return true;
  return calendar.overflow !== null && midnight + calendar.overflow * HOUR >= change.first;
}
