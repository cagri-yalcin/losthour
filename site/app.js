import { changes, clockTime, judge, parse, ScheduleError, SCHEDULERS } from "./losthour.js";
import { isUnsafe, readCalendar } from "./timer.js";

const $ = (id) => document.getElementById(id);
const HOUR = 3600;
const LOOK_AHEAD = 370 * 86400;
const SECONDS = 7; // how long a night lasts on this page
const FALLBACK = "Europe/Berlin";
const calm = matchMedia("(prefers-reduced-motion: reduce)");

const state = { nights: [], night: 0, line: null, zone: "", from: 0, to: 0, at: 0, playing: 0, starts: [] };

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}

function date(wall, options) {
  return new Date(wall * 1000).toLocaleDateString("en-GB", { timeZone: "UTC", ...options });
}

// ------------------------------------------------------------------ the clock

function drawDial() {
  const put = (tag, attributes, text = "") => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    node.textContent = text;
    $("marks").append(node);
  };
  for (let i = 0; i < 60; i += 1) {
    const [x, y] = [Math.sin((i * Math.PI) / 30), -Math.cos((i * Math.PI) / 30)];
    if (i % 5) put("circle", { class: "dot-minute", r: 1.3, cx: 93 * x, cy: 93 * y });
    else put("text", { class: "numeral", x: 80 * x, y: 80 * y + 7.5 }, String(i / 5 || 12));
  }
}

function drawWedge(change) {
  const point = (wall) => {
    const angle = ((wall % (12 * HOUR)) / (12 * HOUR)) * 2 * Math.PI;
    return `${(100 * Math.sin(angle)).toFixed(2)} ${(-100 * Math.cos(angle)).toFixed(2)}`;
  };
  $("wedge").setAttribute("d", `M0 0L${point(change.first)}A100 100 0 0 1 ${point(change.last)}Z`);
  $("wedge").setAttribute("class", change.forward ? "wedge" : "wedge again");
}

function showTime(t) {
  const change = state.nights[state.night];
  const wall = change.wall(t);
  $("hour-hand").setAttribute("transform", `rotate(${((wall % (12 * HOUR)) / (12 * HOUR)) * 360})`);
  $("minute-hand").setAttribute("transform", `rotate(${((wall % HOUR) / HOUR) * 360})`);
  $("now").textContent = clockTime(wall);
  const [from, to] = [clockTime(change.first), clockTime(change.last)];
  let note = date(wall, { weekday: "long", day: "numeric", month: "long" });
  if (change.forward && t >= change.at && t < change.at + HOUR) note = `There was no ${from} to ${to}`;
  if (!change.forward && t >= change.at - change.size && t < change.at) note = `${from} to ${to}, the first time`;
  if (!change.forward && t >= change.at && t < change.at + change.size) note = `${from} to ${to}, once more`;
  $("note").textContent = note;
}

// ------------------------------------------------------------------ the lanes

const share = (t) => `${((t - state.from) / (state.to - state.from)) * 100}%`;

function chooseSpan(change, results) {
  const far = (walls) => walls.map((w) => Math.max(Math.abs(w - change.first), Math.abs(w - change.last)));
  let span = Math.max(3 * HOUR, ...results.flatMap((r) => [...far(r.missing), ...far(r.extra)]).map((s) => s + HOUR));
  const nearest = Math.min(...results.flatMap((r) => r.runs.map((t) => Math.abs(t - change.at))));
  if (nearest > span && Number.isFinite(nearest)) span = nearest + HOUR;
  span = Math.min(span, 26 * HOUR);
  [state.from, state.to] = [change.at - span, change.at + span];
}

function drawRuler(change) {
  const ruler = $("ruler");
  ruler.replaceChildren();
  const hours = (state.to - state.from) / HOUR;
  const wide = ruler.clientWidth || 600;
  const every = [1, 2, 3, 6, 12].find((n) => (wide / hours) * n > 46) || 12;
  const put = (t, text, cls) => {
    const tick = el("span", cls, text);
    tick.style.left = share(t);
    ruler.append(tick);
  };
  const first = Math.ceil(state.from / 900) * 900;
  for (let t = first; t <= state.to; t += 900) {
    const apart = (Math.abs(t - change.at) / HOUR) * (wide / hours);
    if (apart < 44 || change.wall(t) % (every * HOUR)) continue;
    put(t, clockTime(change.wall(t)), "tick");
  }
  put(change.at, `${clockTime(change.at + change.before)} becomes ${clockTime(change.at + change.after)}`, "tick jump");
}

function drawLanes(change, results) {
  const list = $("lanes");
  list.replaceChildren();
  state.starts = [];
  SCHEDULERS.forEach((scheduler, i) => {
    const result = results[i];
    const lane = el("li", `lane ${result.kind}`);
    const who = el("div", "who", scheduler.name);
    who.append(el("small", "", scheduler.where));
    const track = el("div", "track");
    track.setAttribute("aria-hidden", "true");
    const seam = el("span", "seam");
    seam.style.left = share(change.at);
    track.append(seam);

    const seen = result.runs.filter((t) => t >= state.from && t <= state.to);
    if (seen.length > 24) track.classList.add("many");
    const odd = new Set(result.extra);
    for (const t of new Set(seen)) {
      const count = seen.filter((x) => x === t).length;
      const again = result.kind === "twice" && odd.has(change.wall(t));
      const dot = el("span", `start${count > 1 ? " pair" : ""}${count > 1 || again ? " odd" : ""}`, count > 1 ? `×${count}` : "");
      dot.style.left = share(t);
      track.append(dot);
      state.starts.push([t, dot]);
    }
    if (result.kind === "lost") {
      for (const wall of result.missing.slice(0, 1)) {
        const inside = wall >= change.first && wall < change.last && change.forward;
        const t = inside ? change.at : wall - (wall < change.first ? change.before : change.after);
        const never = el("span", "never");
        never.style.left = share(t);
        track.append(never);
        state.starts.push([t, never]);
      }
    }
    lane.append(who, track, el("p", "says", `${result.text[0].toUpperCase()}${result.text.slice(1)}`));
    lane.lastChild.style.margin = "0";
    list.append(lane);
  });
}

function drawHead() {
  let head = document.querySelector(".head");
  if (!head) {
    head = el("div", "head");
    document.querySelector(".lanes").append(head);
  }
  const ruler = $("ruler");
  head.classList.toggle("done", state.at >= state.to);
  head.style.left = `${ruler.offsetLeft + ((state.at - state.from) / (state.to - state.from)) * ruler.clientWidth}px`;
}

function moveTo(t) {
  state.at = t;
  for (const [when, dot] of state.starts) dot.classList.toggle("on", when <= t);
  $("time").value = String(((t - state.from) / (state.to - state.from)) * 1000);
  $("time").setAttribute("aria-valuetext", clockTime(state.nights[state.night].wall(t)));
  showTime(t);
  drawHead();
}

// ----------------------------------------------------------------- the player

function stop() {
  cancelAnimationFrame(state.playing);
  state.playing = 0;
  $("play").textContent = "Play the night";
}

function play() {
  if (calm.matches) return moveTo(state.to);
  cancelAnimationFrame(state.playing);
  if (state.at >= state.to) moveTo(state.from);
  $("play").textContent = "Pause";
  let last = performance.now();
  const step = (now) => {
    const t = state.at + ((now - last) / 1000 / SECONDS) * (state.to - state.from);
    last = now;
    moveTo(Math.min(t, state.to));
    if (t < state.to) state.playing = requestAnimationFrame(step);
    else stop();
  };
  state.playing = requestAnimationFrame(step);
  return undefined;
}

// --------------------------------------------------------------- the question

function advice(change, results) {
  const [from, to] = [clockTime(change.first), clockTime(change.last)];
  const where = state.zone.split("/").pop().replaceAll("_", " ");
  const bad = results.filter((r) => r.kind !== "usual" && r.kind !== "moved");
  if (!bad.length) return `Nothing. In ${where} this line gets through the night with all six.`;
  const near = bad.some((r) => [...r.missing, ...r.extra].some((w) => w >= change.first && w < change.last));
  if (near) return `Move the job out of ${from} to ${to}, the hour that is missing or comes twice in ${where}. Or let the machine run in UTC, where no hour is lost.`;
  if (bad.some((r) => r.kind === "pause")) return "Decide whether the silence matters. If it does, let the machine run in UTC, where the hours go on evenly.";
  return `This one is lost although it is far from ${from}: the clocks change at midnight here, and the library of Kubernetes skips the whole date. Start it by hand on that day, or give the CronJob the time zone Etc/UTC.`;
}

function draw(andPlay) {
  stop();
  const change = state.nights[state.night];
  const results = SCHEDULERS.map((s) => judge(state.line, change, s));
  [...$("nights").children].forEach((b, i) => b.setAttribute("aria-pressed", String(i === state.night)));
  chooseSpan(change, results);
  drawWedge(change);
  drawRuler(change);
  drawLanes(change, results);
  $("advice").textContent = advice(change, results);
  moveTo(state.to);
  if (andPlay && !calm.matches) {
    moveTo(state.from);
    play();
  }
}

function complain(field, text) {
  $("problem").textContent = text;
  for (const id of ["line", "zone"]) $(id).setAttribute("aria-invalid", String(id === field));
}

function nightsOf(zone) {
  const today = Math.floor(Date.now() / 86400000) * 86400;
  return changes(zone, today, today + LOOK_AHEAD).slice(0, 2);
}

function answer(andPlay) {
  let line;
  try {
    line = parse($("line").value);
  } catch (error) {
    if (!(error instanceof ScheduleError)) throw error;
    return complain("line", `${error.message[0].toUpperCase()}${error.message.slice(1)}.`);
  }
  const zone = $("zone").value.trim();
  let nights;
  try {
    nights = nightsOf(zone);
  } catch {
    return complain("zone", "There is no such time zone. Choose one from the list, such as Europe/London.");
  }
  if (!nights.length) {
    return complain("zone", `The clocks do not change in ${zone} in the next year. Every job runs as usual.`);
  }
  complain("", "");
  Object.assign(state, { line, zone, nights, night: Math.min(state.night, nights.length - 1) });
  $("nights").replaceChildren(...nights.map((change, i) => {
    const wall = change.at + change.before;
    const button = el("button", "", `${date(wall, { day: "numeric", month: "long", year: "numeric" })}, ${change.forward ? "forward" : "back"}`);
    button.type = "button";
    button.addEventListener("click", () => {
      state.night = i;
      draw(true);
      remember();
    });
    return button;
  }));
  draw(andPlay);
  return remember();
}

function remember() {
  const query = new URLSearchParams({ line: state.line.text, zone: state.zone, night: String(state.night) });
  history.replaceState(null, "", `#${query}`);
}

// ------------------------------------------------------------------- the timer

function answerTimer() {
  const say = (kind, text) => {
    $("timer-answer").className = kind;
    $("timer-answer").textContent = text;
  };
  let calendar;
  let nights;
  try {
    calendar = readCalendar($("calendar").value);
  } catch (error) {
    if (!(error instanceof ScheduleError)) throw error;
    return say("", `${error.message[0].toUpperCase()}${error.message.slice(1)}.`);
  }
  const zone = calendar.zone || $("zone").value.trim();
  try {
    nights = nightsOf(zone);
  } catch {
    return say("", "Choose a time zone at the top of the page first.");
  }
  if (!nights.length) return say("good", `Safe: the clocks do not change in ${zone} in the next year.`);
  const night = nights.find((change) => isUnsafe(calendar, change));
  if (!night) return say("good", `Not one of them in ${zone}. A start inside the missing hour is still left out.`);
  const day = date(night.first, { day: "numeric", month: "long", year: "numeric" });
  return say("bad", `Not safe in ${zone}: it can stop for good on ${day}. Write ${calendar.withoutSteps} instead.`);
}

function begin() {
  drawDial();
  const zones = Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : [];
  $("zones").append(...zones.map((zone) => new Option("", zone)));
  const asked = new URLSearchParams(location.hash.slice(1));
  const here = Intl.DateTimeFormat().resolvedOptions().timeZone;
  let zone = FALLBACK;
  try {
    if (nightsOf(here).length) zone = here;
  } catch { /* an unknown zone of the visitor: keep the usual one */ }
  $("zone").value = asked.get("zone") || zone;
  $("line").value = asked.get("line") || "30 2 * * *";
  state.night = asked.get("night") === "1" ? 1 : 0;
  answer(true);
  answerTimer();
  if (asked.has("timer")) document.querySelector(".timer").scrollIntoView({ block: "center" });

  $("timer-form").addEventListener("submit", (event) => event.preventDefault());
  $("timer-form").addEventListener("input", answerTimer);
  $("zone").addEventListener("input", answerTimer);
  $("question").addEventListener("submit", (event) => event.preventDefault());
  $("question").addEventListener("input", () => answer(false));
  $("question").addEventListener("change", () => $("problem").textContent || play());
  $("examples").addEventListener("click", (event) => {
    const { line, zone: place, night } = event.target.dataset;
    if (!line) return;
    [$("line").value, $("zone").value, state.night] = [line, place, Number(night || 0)];
    answer(true);
    answerTimer();
  });
  $("play").addEventListener("click", () => (state.playing ? stop() : play()));
  $("time").addEventListener("input", () => {
    stop();
    moveTo(state.from + ($("time").value / 1000) * (state.to - state.from));
  });
  $("copy").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      $("copied").textContent = "Copied.";
    } catch {
      $("copied").textContent = "Copy the address of this page.";
    }
  });
  addEventListener("resize", () => {
    drawRuler(state.nights[state.night]);
    drawHead();
  });
}

begin();
