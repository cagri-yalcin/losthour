// The rules of src/losthour, for the browser. tests/test_page.py compares the two on random
// lines, and both with what the real programs did (tests/real.json).

const MINUTE = 60;
const HOUR = 3600;
const DAY = 86400;
export const AROUND = 26 * HOUR;

// ---------------------------------------------------------------- the schedule

const MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split(" ");
const DAYS = "sun mon tue wed thu fri sat".split(" ");
const FIELDS = [
  ["minute", 0, 59, []], ["hour", 0, 23, []], ["day of the month", 1, 31, []],
  ["month", 1, 12, MONTHS], ["day of the week", 0, 7, DAYS],
];
const NAMES = {
  "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *",
  "@weekly": "0 0 * * 0", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@hourly": "0 * * * *",
};

export class ScheduleError extends Error {}

function number(text, name, first, last, words) {
  const word = words.indexOf(text.toLowerCase());
  if (word < 0 && !/^[0-9]+$/.test(text)) throw new ScheduleError(`"${text}" is no ${name}`);
  const value = word < 0 ? Number(text) : word + first;
  if (value < first || value > last) {
    throw new ScheduleError(`the ${name} is ${value}, and has to be from ${first} to ${last}`);
  }
  return value;
}

function field(text, [name, first, last, words], zero = false) {
  const found = new Set();
  for (const part of text.split(",")) {
    const [span, step, ...rest] = part.split("/");
    if (rest.length) throw new ScheduleError(`"${part}" has more than one step`);
    const every = step === undefined ? 1 : number(step, `step for the ${name}`, 1, last + 1, []);
    let a = zero ? 0 : first;
    let b = last;
    if (span !== "*") {
      const dash = span.indexOf("-");
      a = number(dash < 0 ? span : span.slice(0, dash), name, first, last, words);
      b = dash < 0 ? a : number(span.slice(dash + 1), name, first, last, words);
      if (step !== undefined && dash < 0) {
        throw new ScheduleError(`"${part}": the programs do not agree on what this means; write a range`);
      }
    }
    if (a > b) throw new ScheduleError(`"${part}" goes backwards`);
    for (let n = a; n <= b; n += every) found.add(n);
  }
  if (zero) found.delete(0);
  return found;
}

export function parse(text) {
  const parts = (NAMES[text.trim().toLowerCase()] || text).trim().split(/\s+/);
  if (parts.length !== 5) throw new ScheduleError("a schedule has five fields, such as 30 2 * * *");
  const [minutes, hours, days, months, weekdays] = parts.map((part, i) => field(part, FIELDS[i]));
  const star = (part) => part.startsWith("*");
  return {
    text: text.trim(), minutes, hours, days, months,
    weekdays: new Set([...weekdays].map((d) => d % 7)),
    busyboxDays: field(parts[2], FIELDS[2], true),
    either: !star(parts[2]) && !star(parts[4]),
    eitherStrict: parts[2] !== "*" && parts[4] !== "*",
    star: star(parts[0]) || star(parts[1]),
  };
}

// Times on the wall are kept as seconds, as if the wall hung in UTC.
const show = (wall) => new Date(wall * 1000);
const div = (a, b) => Math.floor(a / b);

function onDay(line, wall, strict, busybox) {
  const date = show(wall);
  if (!line.months.has(date.getUTCMonth() + 1)) return false;
  const day = (busybox ? line.busyboxDays : line.days).has(date.getUTCDate());
  const weekday = line.weekdays.has(date.getUTCDay());
  return (strict ? line.eitherStrict : line.either) ? day || weekday : day && weekday;
}

function fits(line, wall, strict = false, busybox = false) {
  return line.minutes.has(div(wall, MINUTE) % 60) && line.hours.has(div(wall, HOUR) % 24) &&
    onDay(line, wall, strict, busybox);
}

// ------------------------------------------------------------------ the clocks

const formats = new Map();

function offset(zone, moment) {
  if (!formats.has(zone)) {
    formats.set(zone, new Intl.DateTimeFormat("en-US", {
      timeZone: zone, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric",
      hour: "numeric", minute: "numeric", second: "numeric",
    }));
  }
  const p = Object.fromEntries(formats.get(zone).formatToParts(moment * 1000).map((x) => [x.type, x.value]));
  return Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second) / 1000 - moment;
}

function makeChange(at, before, after) {
  return {
    at, before, after, forward: after > before, size: Math.abs(after - before),
    first: at + Math.min(before, after), last: at + Math.max(before, after),
    offset: (moment) => (moment < at ? before : after),
    wall: (moment) => moment + (moment < at ? before : after),
  };
}

export function changes(zone, start, end) {
  const found = [];
  for (let low = start; low < end; low += 6 * HOUR) {
    let [a, b] = [low, Math.min(low + 6 * HOUR, end)];
    const [before, after] = [offset(zone, a), offset(zone, b)];
    if (before === after) continue;
    while (b - a > 1) {
      const middle = div(a + b, 2);
      if (offset(zone, middle) === before) a = middle;
      else b = middle;
    }
    found.push(makeChange(b, before, after));
  }
  return found;
}

// -------------------------------------------------------------- the schedulers

function everyMinute(line, change, start, end, strict = false, busybox = false) {
  const runs = [];
  for (let t = start; t < end; t += MINUTE) if (fits(line, change.wall(t), strict, busybox)) runs.push(t);
  return runs;
}

// The main loop of Vixie cron, for one line on its own.
function vixie(line, change, start, end) {
  const runs = [];
  let now = start;
  let queued = false;
  const clock = () => div(change.wall(now), MINUTE);
  const add = (minute, star, fixed) => {
    if ((line.star ? star : fixed) && fits(line, minute * MINUTE)) queued = true;
  };
  const startJobs = () => {
    const started = queued;
    if (queued) runs.push(now - (now % MINUTE));
    queued = false;
    return started;
  };
  let running = clock();
  let virtual = running;
  for (;;) {
    while (clock() === running) now += MINUTE - (now % MINUTE) + 1;
    if (now >= end) return runs;
    running = clock();
    const ahead = running - virtual;
    if (ahead === 1 || ahead > 180 || ahead <= -180) {
      virtual = running;
      add(running, true, true);
    } else if (ahead <= 0) {
      add(running, true, false);
    } else {
      const few = ahead <= 5;
      if (!few) add(running, true, false);
      do {
        if (startJobs()) now += 10;
        virtual += 1;
        add(virtual, few, true);
      } while (virtual < running && (few || clock() === running));
    }
    startJobs();
  }
}

function systemd(line, change, start, end) {
  const again = (t) => !change.forward && t >= change.at && t < change.at + change.size;
  return everyMinute(line, change, start, end).filter((t) => !again(t));
}

function apscheduler(line, change, start, end) {
  const runs = everyMinute(line, change, start, end);
  if (!change.forward) return runs;
  for (let wall = change.first; wall < change.last; wall += MINUTE) {
    if (!fits(line, wall)) continue;
    const moved = change.at + wall - change.first;
    return [...runs.filter((t) => t < change.at || t > moved), moved].sort((a, b) => a - b);
  }
  return runs;
}

// Next() of robfig/cron v3.0.1, step by step.
function kubernetes(line, change, start, end) {
  const { wall } = change;
  const hourOf = (t) => div(wall(t), HOUR) % 24;
  const minuteOf = (t) => div(wall(t), MINUTE) % 60;
  const midnight = (w) => w - (w % DAY);
  const moment = (wanted) => {
    let shift = change.offset(wanted);
    if ((wanted >= change.at) !== (wanted - shift >= change.at)) shift = change.offset(wanted - shift);
    return wanted - shift;
  };
  const following = (from) => {
    let t = from + 1;
    let touched = false;
    while (t < end) {
      const date = show(wall(t));
      if (!line.months.has(date.getUTCMonth() + 1)) {
        t = moment(Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 1) / 1000);
        touched = true;
        continue;
      }
      let again = false;
      while (!again && t < end && !onDay(line, wall(t), true, false)) {
        t = moment((touched ? wall(t) : midnight(wall(t))) + DAY);
        touched = true;
        const hour = hourOf(t);
        if (hour) t += ((hour > 12 ? 24 : 0) - hour) * HOUR;
        again = show(wall(t)).getUTCDate() === 1;
      }
      while (!again && !line.hours.has(hourOf(t))) {
        t = (touched ? t : moment(wall(t) - (wall(t) % HOUR))) + HOUR;
        touched = true;
        again = hourOf(t) === 0;
      }
      while (!again && !line.minutes.has(minuteOf(t))) {
        t = (touched ? t : t - (t % MINUTE)) + MINUTE;
        touched = true;
        again = minuteOf(t) === 0;
      }
      if (again) continue;
      if (t % MINUTE === 0) return t < end ? t : null;
      t += MINUTE - (t % MINUTE);
      touched = true;
    }
    return null;
  };
  const runs = [];
  for (let t = following(start - 1); t !== null; t = following(t)) runs.push(t);
  return runs;
}

export const SCHEDULERS = [
  { key: "cron", name: "cron", where: "Debian, Ubuntu", rule: vixie },
  { key: "cronie", name: "cronie", where: "Fedora, RHEL, Arch", rule: vixie },
  { key: "busybox", name: "BusyBox crond", where: "Alpine", strict: true, busybox: true,
    rule: (line, change, start, end) => everyMinute(line, change, start, end, true, true) },
  { key: "systemd", name: "systemd timer", where: "OnCalendar=", rule: systemd },
  { key: "kubernetes", name: "Kubernetes", where: "CronJob", strict: true, rule: kubernetes },
  { key: "apscheduler", name: "APScheduler 3", where: "Python", rule: apscheduler },
];

// ----------------------------------------------------------------- the verdict

export const clockTime = (wall) => show(wall).toISOString().slice(11, 16);

function times(walls) {
  const shown = [...new Set(walls.map(clockTime))];
  return shown.slice(0, 3).join(", ") + (shown.length > 3 ? ` and ${shown.length - 3} more` : "");
}

// What is in the first list and not in the second, each as often as it is missing there.
function without(list, other) {
  const rest = new Map();
  for (const x of other) rest.set(x, (rest.get(x) || 0) + 1);
  return list.filter((x) => {
    const left = rest.get(x) || 0;
    if (left) rest.set(x, left - 1);
    return !left;
  }).sort((a, b) => a - b);
}

export function judge(line, change, scheduler) {
  const [start, end] = [change.at - AROUND, change.at + AROUND];
  const runs = scheduler.rule(line, change, start - 120, end).filter((t) => t >= start);
  const wanted = [];
  for (let w = change.wall(start); w < change.wall(end); w += MINUTE) {
    if (fits(line, w, scheduler.strict, scheduler.busybox)) wanted.push(w);
  }
  const result = (kind, text, missing = [], extra = []) => ({ kind, text, missing, extra, runs, wanted });

  const hour = Math.max(change.size, HOUR);
  const [begin, finish] = [change.first - 6 * hour, change.last + 6 * hour];
  const edges = [begin, ...wanted.filter((w) => w >= begin && w <= finish), finish];
  if (edges.every((w, i) => !i || w - edges[i - 1] <= hour)) {
    for (let i = 1; i < runs.length; i += 1) {
      const [a, b] = [runs[i - 1], runs[i]];
      if (b - a > hour && a >= change.at - 2 * change.size && a <= change.at + change.size) {
        const minutes = String(div((b - a) % HOUR, MINUTE)).padStart(2, "0");
        return result("pause", `nothing for ${div(b - a, HOUR)} h ${minutes} min after ${clockTime(change.wall(a))}`);
      }
    }
    return result("usual", "as usual");
  }
  const shown = runs.map(change.wall);
  const missing = without(wanted, shown);
  const extra = without(shown, wanted);
  const some = (walls) => new Set(walls).size > 1;
  if (missing.length > extra.length) {
    const instead = extra.length ? `, one start at ${times(extra)}` : "";
    return result("lost", `${times(missing)} ${missing.length > 1 ? "do" : "does"} not run${instead}`, missing, extra);
  }
  if (extra.length > missing.length) {
    return result("twice", `${times(extra)} ${some(extra) ? "run" : "runs"} twice`, missing, extra);
  }
  if (!missing.length) return result("usual", "as usual");
  const often = new Map();
  for (const t of runs) often.set(t, (often.get(t) || 0) + 1);
  const [same, count] = [...often].reduce((best, x) => (x[1] > best[1] ? x : best));
  if (count > 1) return result("together", `started ${count} times at ${clockTime(change.wall(same))}`, missing, extra);
  return result("moved", `${times(missing)} ${some(missing) ? "run" : "runs"} at ${times(extra)}`, missing, extra);
}
