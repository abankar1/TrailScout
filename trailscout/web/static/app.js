"use strict";
// TrailScout page: the plan form, calendar import, the browser's run log and the results.
// A plan is for a run or a hike (walking pace). On the public site everything a visitor saves
// (runs and hikes, calendar busy times, last choices) stays in this browser's localStorage and
// is sent only with the plan it's used for. Plans the agents made are kept there too, for
// PLAN_KEEP_H hours, so the same search again shows at once.

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const KEYS = {runs: "trailscout.runs", calendar: "trailscout.calendar", agent: "trailscout.agent", choices: "trailscout.choices",
  plans: "trailscout.plans"};
const DEMO = "Demo data (no location)";
const SAVED = "Your saved location";
const COORDS = /^\s*-?\d{1,2}(\.\d+)?\s*,\s*-?\d{1,3}(\.\d+)?\s*$/;
const CHOICES = ["activity", "near", "radius", "start", "end", "effort", "minutes", "km", "difficulty", "shape", "surroundings"];
const RUN_HISTORY_DAYS = 60;
const MAX_RUNS = 200;
const MAX_CALENDAR_CHARS = 1024 * 1024;
let opts = null;

// ---------- small helpers ----------
const store = {
  get(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private mode or full */ } },
  drop(key) { try { localStorage.removeItem(key); } catch { /* ignore */ } },
};

function isoDay(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function addDays(iso, n) { const d = new Date(`${iso}T12:00:00`); d.setDate(d.getDate() + n); return isoDay(d); }
function niceDay(iso) { return new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, {weekday: "short", day: "numeric", month: "short"}); }
function nextMorning() { const now = new Date(); return now.getHours() >= 10 ? addDays(isoDay(now), 1) : isoDay(now); }
// A search with no calendar plans for any time of the day: today, or tomorrow once today is nearly over.
function searchDay() { const now = new Date(); return now.getHours() >= 16 ? addDays(isoDay(now), 1) : isoDay(now); }
function detail(data) { return typeof data?.detail === "string" ? data.detail : "The request was rejected."; }
function post(url, body) {
  return fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
}
function scrollMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
}

function showError(text) {
  $("plan-error").textContent = text;
  $("plan-notice").textContent = "";
  if (text) $("plan-error").scrollIntoView({behavior: scrollMotion(), block: "nearest"});
}

// ---------- options and the form ----------
function planner() {
  if (opts.public) return $("agent-mode").checked ? "hosted" : "rules";
  return document.querySelector('input[name="planner"]:checked')?.value;
}

function showFields() {
  const replay = planner() === "replay";
  // On a phone the bar's fields stack, so one recorded-day field would make it much shorter and
  // pull the planners up under your finger: it keeps the height it had.
  const bar = document.querySelector(".bar");
  if (replay && window.matchMedia("(max-width: 860px)").matches) {
    if (!bar.style.minHeight) bar.style.minHeight = `${bar.getBoundingClientRect().height}px`;
  } else {
    bar.style.minHeight = "";
  }
  // Only the bar's fields swap. The recorded demos are run plans on fixed inputs, so the Run or
  // Hike switch and More options stay where they are, switched off, and nothing else moves.
  $("replay-fields").classList.toggle("hidden", !replay);
  document.querySelectorAll(".live").forEach((el) =>
    el.classList.toggle("hidden", replay || (el.classList.contains("when") && !whenShown())));
  document.querySelectorAll(".seg-btn").forEach((b) => { b.disabled = replay; });
  $("more-toggle").disabled = replay;
  $("more").inert = replay;
  $("more").classList.toggle("off", replay);
  plannerNote();
  $("pass-box").classList.toggle("hidden", !(opts.public && opts.agent_mode.passphrase && planner() === "hosted"));
  showActivity();
}

// The day and times show when a calendar sets the window: always on your own computer (the
// demo calendar, or one you import), and on the public site once the visitor imports one.
// Without one, a search is for any time of the day.
function whenShown() { return !opts.public || Boolean(calendar()); }

// "Back by" stays after "Start after": an end at or before the start moves to 30 minutes after it.
function laterBy(hhmm, minutes) {
  const [h, m] = hhmm.split(":").map(Number);
  const t = Math.min(h * 60 + m + minutes, 23 * 60 + 59);
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}

function keepEndAfterStart() {
  const start = $("start").value, end = $("end").value;
  $("end").min = start;
  if (start && end && end <= start) $("end").value = laterBy(start, 30);
}

// ---------- run or hike ----------
const WORDS = {
  run: {plan: "Plan a run", when: "When can you run?", kind: "What kind of run?",
    hint: "Length keeps trails within 20%. With effort blank and any length, the planner decides from your recent runs."},
  hike: {plan: "Plan a hike", when: "When can you hike?", kind: "What kind of hike?",
    hint: "Length keeps trails within 20%. Times are at walking pace. With effort blank and any length, the planner "
      + "decides from your recent hikes and runs."},
};

// What the form plans: the recorded demo days are run plans, whatever the field says.
function activity() { return planner() !== "replay" && $("activity").value === "hike" ? "hike" : "run"; }

function showActivity() {
  const words = WORDS[activity()];
  document.querySelectorAll(".seg-btn").forEach((b) =>
    b.setAttribute("aria-checked", String(b.dataset.activity === activity())));
  $("plan-title").textContent = words.plan;
  $("when-title").textContent = words.when;
  $("kind-title").textContent = words.kind;
  $("kind-hint").textContent = words.hint;
}

function changeActivity() {
  showActivity();
  showError("");
}

function showLogActivity() {
  $("log-save").textContent = $("log-activity").value === "hike" ? "Save hike" : "Save run";
}

function setupPlanners() {
  $("planner-box").classList.remove("hidden");
  $("planners").innerHTML = opts.backends.map((b) => `
    <label class="planner ${b.available ? "" : "off"}" title="${esc(b.why)}">
      <input type="radio" name="planner" value="${esc(b.id)}" ${b.available ? "" : "disabled"} ${b.id === opts.default && b.available ? "checked" : ""}>
      <span>${esc(b.label)}</span>
    </label>`).join("");
  if (!planner()) document.querySelector('input[name="planner"]:not(:disabled)').checked = true;
  document.querySelectorAll('input[name="planner"]').forEach((r) => r.addEventListener("change", showFields));
  $("scenario").innerHTML = opts.scenarios.map((s) => `<option value="${esc(s.day)}">${esc(s.day)} · ${esc(s.title)}</option>`).join("");
  $("scenario").addEventListener("change", plannerNote);
  plannerNote();
}

// What the chosen planner does, in a line that's always there, so choosing one shows something
// and the page below doesn't move.
function plannerNote() {
  $("planner-note").classList.toggle("hidden", Boolean(opts.public));   // the public switch has its own line
  if (opts.public) return;
  const b = opts.backends.find((x) => x.id === planner());
  const s = planner() === "replay" && opts.scenarios.find((x) => x.day === $("scenario").value);
  $("planner-note").textContent = b ? b.why + (s ? ` Recorded with ${s.recorder}.` : "") : "";
}

function setupAgentMode() {
  const a = opts.agent_mode;
  $("agent-box").classList.remove("hidden");
  const usable = a.available && !a.used_up;
  $("agent-mode").disabled = !usable;
  $("agent-mode").checked = usable && store.get(KEYS.agent, true);
  const left = usable && a.left_today <= 10 ? ` ${a.left_today} agent plans left today.` : "";
  $("agent-why").textContent = `${a.why}${left}${usable ? " Off: the rules plan at once." : ""}`;
  $("agent-mode").addEventListener("change", () => { store.set(KEYS.agent, $("agent-mode").checked); showFields(); });
  $("log-where").textContent = "Saved in this browser only, and sent with your plans so the planner knows how "
    + "you've been running and hiking.";
}

// "52 min" or "1 h 30 min", for a length saved from before the list of lengths.
function lengthLabel(minutes) {
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
}

function restoreChoices() {
  const saved = store.get(KEYS.choices, {});
  for (const id of CHOICES) {
    const value = saved[id];
    if (typeof value !== "string" || !value) continue;
    if (id === "near" && value === SAVED && !opts.has_location) continue;
    // The older page saved the times it suggested too: keep only those it marked as typed.
    if ((id === "start" || id === "end") && saved.v !== 2 && saved.own_times !== true) continue;
    if (id === "minutes" && ![...$(id).options].some((o) => o.value === value)) {
      if (!(Number.isInteger(Number(value)) && Number(value) > 0)) continue;
      $(id).add(new Option(lengthLabel(Number(value)), value));
    }
    $(id).value = value;
  }
  keepEndAfterStart();
  if ($("radius").value === "") $("radius").value = "6";
}

function saveChoices() {
  store.set(KEYS.choices, {...Object.fromEntries(CHOICES.map((id) => [id, $(id).value])), v: 2});
}

async function loadOptions() {
  opts = await (await fetch("/api/options")).json();
  const today = isoDay(new Date());
  $("day").value = nextMorning();
  if (opts.max_days_ahead) { $("day").min = today; $("day").max = addDays(today, opts.max_days_ahead); }
  $("log-day").value = today;
  $("log-day").max = today;
  const radius = String(Math.round(opts.radius_km));
  if (![...$("radius").options].some((o) => o.value === radius)) $("radius").add(new Option(`${radius} km`, radius));
  $("radius").value = radius;
  if (opts.public) setupAgentMode(); else setupPlanners();
  restoreChoices();
  if (OPTION_FIELDS.some((id) => $(id).value)) setMore(true);   // show choices kept from last time
  showMoreCount();
  $("calendar-sample").classList.toggle("hidden", !opts.sample_calendar);
  $("live-preview").classList.toggle("hidden", Boolean(opts.public));   // the local tool's link to the public site
  showCalendar();
  showRuns();
  showFields();
  showLogActivity();   // a browser may have restored the log form's Run or hike choice
}

// ---------- "More options": the kind of trail, the radius and the calendar ----------
const OPTION_FIELDS = ["effort", "km", "shape", "surroundings"];   // difficulty and length are in the bar

function setMore(open) {
  $("more-toggle").setAttribute("aria-expanded", String(open));
  $("more").classList.toggle("hidden", !open);
}

function showMoreCount() {
  const n = OPTION_FIELDS.filter((id) => $(id).value).length + (calendar() ? 1 : 0);
  $("more-toggle").textContent = n ? `More options (${n} set)` : "More options";
}

// ---------- calendar import: busy times only ----------
// Only these lines leave the browser: times, repeat rules and time zones. Titles, places,
// notes, guests, links and alarms are dropped here, and event ids are replaced by numbers.
const KEEP = new Set(["BEGIN", "END", "VERSION", "DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE",
  "RECURRENCE-ID", "UID", "STATUS", "TRANSP", "TZID", "TZOFFSETFROM", "TZOFFSETTO", "X-WR-TIMEZONE"]);
const SKIP = new Set(["VALARM", "VTODO", "VJOURNAL", "VFREEBUSY", "VAVAILABILITY"]);

function stripCalendar(text, cutoff) {
  const lines = text.replace(/\r\n?/g, "\n").replace(/\n[ \t]/g, "").split("\n");
  const out = [], ids = new Map();
  let skipping = 0, event = null;
  for (const line of lines) {
    const m = /^([A-Za-z0-9-]+)[;:]/.exec(line);
    if (!m) continue;
    const name = m[1].toUpperCase();
    const value = line.slice(line.indexOf(":") + 1).trim().toUpperCase();
    if (name === "BEGIN" && (skipping || SKIP.has(value))) { skipping++; continue; }
    if (skipping) { if (name === "END") skipping--; continue; }
    if (!KEEP.has(name)) continue;
    let kept = line;
    if (name === "UID") {
      if (!ids.has(value)) ids.set(value, `e${ids.size + 1}`);
      kept = `UID:${ids.get(value)}`;
    }
    if (name === "BEGIN" && value === "VEVENT") { event = [kept]; continue; }
    if (event) {
      event.push(kept);
      if (name === "END" && value === "VEVENT") { if (stillMatters(event, cutoff)) out.push(...event); event = null; }
      continue;
    }
    out.push(kept);
  }
  return out.join("\r\n") + "\r\n";
}

// A one-off event that ended before the cutoff (YYYYMMDD) can't matter; repeating ones might.
function stillMatters(event, cutoff) {
  if (event.some((l) => /^(RRULE|RDATE)[;:]/i.test(l))) return true;
  const dates = event.filter((l) => /^(DTSTART|DTEND)[;:]/i.test(l)).map((l) => (/:(\d{8})/.exec(l) || [])[1]).filter(Boolean);
  return !dates.length || dates.some((d) => d >= cutoff);
}

function calendar() {
  const cal = store.get(KEYS.calendar, null);
  return cal && cal.first && cal.busy ? cal : null;
}

// The busy times for one day: an array (maybe empty) when the calendar covers it, else null.
function calendarFor(day) {
  const cal = calendar();
  if (!cal || day < cal.first || day > addDays(cal.first, cal.days - 1)) return null;
  return (cal.busy[day] || []).slice(0, 40);
}

function showCalendar() {
  const cal = calendar(), day = $("day").value, status = $("calendar-status");
  showMoreCount();
  $("calendar-clear").classList.toggle("hidden", !cal);
  if (!cal) {
    status.textContent = opts.public ? "Import your calendar to plan around a busy morning: a day and times appear, and its busy times set the window."
      : "No calendar imported: the demo calendar sets the window unless you set your times.";
    return;
  }
  const last = addDays(cal.first, cal.days - 1);
  const from = `Your calendar (${cal.files.join(", ")}) covers ${niceDay(cal.first)} to ${niceDay(last)}.`;
  const busy = day ? calendarFor(day) : null;
  if (!day) status.textContent = from;
  else if (busy === null) status.textContent = `${from} For ${niceDay(day)}, set your times or import it again.`;
  else if (!busy.length) status.textContent = `${from} Nothing before noon on ${niceDay(day)}. Blank times: your calendar sets the window.`;
  else status.textContent = `${from} ${niceDay(day)}: busy ${busy.map((b) => `${b.start}–${b.end}`).join(", ")}. Blank times: your calendar sets the window.`;
}

async function importCalendar(files) {
  if (!files.length) return;
  const today = isoDay(new Date());
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const cutoff = addDays(today, -1).replaceAll("-", "");
  const busy = {}, names = [];
  $("calendar-status").textContent = "Reading your calendar…";
  try {
    for (const file of files) {
      if (file.size > 50 * 1024 * 1024) throw new Error(`${file.name} is too large to read.`);
      const ics = stripCalendar(await file.text(), cutoff);
      if (ics.length > MAX_CALENDAR_CHARS) throw new Error(`${file.name} has too many repeating events to read.`);
      const res = await post("/api/calendar", {ics, tz, first: today});
      const data = await res.json();
      if (!res.ok) throw new Error(`${file.name}: ${detail(data)}`);
      for (const [day, times] of Object.entries(data.busy)) (busy[day] ||= []).push(...times);
      names.push(file.name);
    }
    for (const day of Object.keys(busy)) busy[day].sort((a, b) => a.start.localeCompare(b.start));
    store.set(KEYS.calendar, {first: today, days: opts.calendar_days, busy, files: names});
    showCalendar();
    showFields();   // a calendar brings the day and times
  } catch (err) {
    $("calendar-status").textContent = err.message || "That calendar couldn't be read.";
  } finally {
    $("calendar-file").value = "";
  }
}

// On your own computer: import the made-up data/sample-calendar.ics as if you'd picked it.
async function importSample() {
  try {
    const res = await fetch("/api/sample-calendar");
    if (!res.ok) throw new Error();
    await importCalendar([new File([await res.text()], "sample-calendar.ics", {type: "text/calendar"})]);
  } catch {
    $("calendar-status").textContent = "The sample calendar couldn't be loaded.";
  }
}

function removeCalendar() {
  store.drop(KEYS.calendar);
  store.drop(KEYS.plans);             // kept plans were made from it
  showCalendar();
  showFields();   // no calendar: no day or times on the public site
}

// ---------- the browser's run log (public site): runs and hikes ----------
// Entries the server would refuse are skipped, so one bad entry can't block every plan.
const text120 = (s) => typeof s === "string" && s.length >= 1 && s.length <= 120;
function savedRuns() {
  return store.get(KEYS.runs, []).filter((r) => r && typeof r.date === "string"
    && text120(r.trail_id) && text120(r.trail_name));
}

function recentRuns(day) {
  const first = addDays(day, -RUN_HISTORY_DAYS);
  return savedRuns().filter((r) => r.date >= first && r.date < day).slice(-MAX_RUNS)
    .map(({date, trail_id, trail_name, km, minutes, effort, activity}) =>
      ({date, trail_id, trail_name, km, minutes, effort, ...(activity === "hike" ? {activity} : {})}));
}

function plural(n, word) { return `${n} ${word}${n === 1 ? "" : "s"}`; }

function showRuns() {
  if (!opts.public) return;
  const saved = savedRuns(), hikes = saved.filter((r) => r.activity === "hike").length;
  const runs = saved.length - hikes;
  $("runs-box").classList.toggle("hidden", saved.length === 0);
  const parts = [runs || !hikes ? plural(runs, "run") : "", hikes ? plural(hikes, "hike") : ""].filter(Boolean);
  $("runs-count").textContent = `${parts.join(" and ")} saved in this browser.`;
}

// ---------- planning ----------
function liveBody(backend) {
  const body = {backend};
  const kind = activity();
  if (kind === "hike") body.activity = "hike";
  const when = whenShown();
  const day = when ? $("day").value : searchDay();
  if (!day) throw new Error("Pick a day first.");
  body.day = day;
  body.radius_km = Number($("radius").value) || 6;
  const near = $("near").value.trim();
  if (near === DEMO) body.offline = true;
  else if (near && near !== SAVED) body.near = near;
  else if (!near && opts.public) throw new Error("Say where first: start typing a town, or pick Demo data.");
  else if (!near && !opts.has_location) body.offline = true;
  for (const id of ["effort", "difficulty", "shape", "surroundings"]) if ($(id).value) body[id] = $(id).value;
  const minutes = $("minutes").value.trim(), km = $("km").value.trim();
  if (minutes) {
    if (!(Number.isInteger(Number(minutes)) && Number(minutes) > 0)) throw new Error("Minutes must be a whole number, like 45.");
    body.minutes = Number(minutes);
  }
  if (km) {
    if (!(Number(km) > 0)) throw new Error("Trail length must be a number of km, like 8.");
    body.km = Number(km);
  }
  if (when && $("start").value) body.start = $("start").value;
  if (when && $("end").value) body.end = $("end").value;
  if (body.start && body.end && body.end <= body.start) throw new Error("“Back by” must be after “Start after”.");
  const busy = calendarFor(day);
  if (busy !== null) body.busy = busy;
  if (opts.public) {
    body.runs = recentRuns(day);
    if (backend === "hosted" && opts.agent_mode.passphrase) body.passphrase = $("passphrase").value;
  }
  return body;
}

const WORKING = {
  rules: "Checking the forecast and nearby trails…",
  replay: "Replaying the recorded agents…",
  hosted: "The agents are planning",
  qwen: "The agents are planning on this computer (a few minutes)",
};

// ---------- plans kept in this browser ----------
// The agents take a minute or more, so the same search again (same place, day, choices,
// calendar and logged runs) shows the plan they made, at once. Kept a few hours, since the
// forecast moves; "Plan again" asks the agents afresh. The rules are instant: never kept.
const PLAN_KEEP_H = 3;
const MAX_KEPT_PLANS = 8;
const KEPT_BACKENDS = ["hosted", "qwen"];

function planKey(body) {
  const {passphrase, ...rest} = body;     // the passphrase doesn't change the plan
  return JSON.stringify(rest);
}
function keptPlans() {
  const now = Date.now();
  return store.get(KEYS.plans, []).filter((p) => p && p.key && now - p.at < PLAN_KEEP_H * 3600e3);
}
function keptPlan(body) {
  if (!KEPT_BACKENDS.includes(body.backend)) return null;
  const key = planKey(body);
  return keptPlans().find((p) => p.key === key) || null;
}
function keepPlan(body, result) {
  if (!KEPT_BACKENDS.includes(body.backend) || result.path !== "crew") return;   // not a fallback to the rules
  const key = planKey(body);
  const plans = [{key, at: Date.now(), result}, ...keptPlans().filter((p) => p.key !== key)];
  store.set(KEYS.plans, plans.slice(0, MAX_KEPT_PLANS));
}

function setBusy(busy, backend) {
  $("plan-btn").disabled = busy;
  $("progress").classList.toggle("hidden", !busy);
  if (!busy) return;
  $("progress-text").textContent = WORKING[backend] || "Planning…";
  $("placeholder").classList.add("hidden");
  $("progress").scrollIntoView({behavior: scrollMotion(), block: "nearest"});
}

// What the plan is doing now (finding trails, which agent is working) and for how long.
function progress(job, backend) {
  if (job.status === "queued") {
    $("progress-text").textContent = job.position ? `Waiting for a free planner (${job.position} ahead)…` : "Starting…";
  } else {
    const stage = (job.stage || WORKING[backend] || "Planning").replace(/…$/, "");
    $("progress-text").textContent = `${stage}… ${job.elapsed_s} s`;
  }
}

let active = null;   // the plan being waited for: {job, stopped}

// The plan, or null once it's stopped.
async function poll(run, backend) {
  const slow = backend === "hosted" || backend === "qwen";
  const started = Date.now();
  for (;;) {
    await sleep(slow ? 1000 : 600);
    if (run.stopped) return null;
    const res = await fetch(`/api/plan/${encodeURIComponent(run.job)}`);
    const data = await res.json();
    if (run.stopped || data.status === "stopped") return null;
    if (!res.ok) throw new Error(detail(data));
    if (data.status === "done") return data.result;
    if (data.status === "error") throw new Error(data.error || "Something went wrong while planning.");
    progress(data, backend);
    if (Date.now() - started > 10 * 60 * 1000) throw new Error("The plan is taking too long. Please try again.");
  }
}

function stopJob(job) {
  post(`/api/plan/${encodeURIComponent(job)}/stop`, {}).catch(() => { /* it ends on its own */ });
}

// Stop at once on the page; the server ends the plan at its next step.
function stopPlan() {
  const run = active;
  if (!run) return;
  run.stopped = true;
  active = null;
  setBusy(false);
  if (run.job) stopJob(run.job);
  if ($("output").classList.contains("hidden")) $("placeholder").classList.remove("hidden");
  $("plan-notice").textContent = "Stopped. Change anything you like and plan again.";
}

async function runPlan(body, {fresh = false} = {}) {
  showError("");
  const kept = fresh ? null : keptPlan(body);
  if (kept) {
    render(kept.result, "", {at: kept.at, body});
    return;
  }
  const run = {job: null, stopped: false};
  active = run;
  setBusy(true, body.backend);
  let note = "";
  try {
    let res = await post("/api/plan", body);
    let data = await res.json();
    if (res.status === 429 && body.backend === "hosted") {   // agent mode is used up: the rules plan instead
      note = `Agent mode: ${detail(data)} The rules planned this one.`;
      body = {...body, backend: "rules"};
      delete body.passphrase;
      $("progress-text").textContent = WORKING.rules;
      res = await post("/api/plan", body);
      data = await res.json();
    }
    if (!res.ok) throw new Error(detail(data));
    run.job = data.job;
    if (run.stopped) return stopJob(run.job);           // Stop was pressed before the plan started
    const result = await poll(run, body.backend);
    if (!result) return;
    keepPlan(body, result);
    render(result, note);
  } catch (err) {
    if (run.stopped) return;
    showError(err.message || "Could not reach TrailScout. Check your connection and try again.");
    if (!$("output").classList.contains("hidden")) return;
    $("placeholder").classList.remove("hidden");
  } finally {
    if (active === run) {
      active = null;
      setBusy(false);
    }
  }
}

$("plan-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const backend = planner();
  let body;
  try {
    if (backend === "replay") {
      if (!$("scenario").value) throw new Error("No recorded day to replay.");
      body = {backend, day: $("scenario").value};
    } else {
      body = liveBody(backend);
      saveChoices();
    }
  } catch (err) {
    showError(err.message);
    return;
  }
  runPlan(body);
});

// ---------- results ----------
function miniMarkdown(text) {
  const out = [];
  let list = false;
  for (const raw of String(text || "").split("\n")) {
    const line = esc(raw.trim()).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`(.+?)`/g, "<code>$1</code>");
    const item = line.match(/^[-*] (.*)/);
    if (item) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${item[1]}</li>`); continue; }
    if (list) { out.push("</ul>"); list = false; }
    const head = line.match(/^#{1,6} (.*)/);
    if (head) out.push(`<h3>${head[1]}</h3>`);
    else if (line) out.push(`<p>${line}</p>`);
  }
  if (list) out.push("</ul>");
  return out.join("");
}

function treeHtml(node) {
  const by = node.by ? `<span class="by">${esc(node.by)}</span>` : "";
  const long = (node.detail || "").length > 240;
  const text = node.detail
    ? `<div class="d${long ? " clamp" : ""}">${esc(node.detail)}</div>${long ? '<button type="button" class="more">Show more</button>' : ""}`
    : "";
  const kids = node.children.length ? `<ul>${node.children.map(treeHtml).join("")}</ul>` : "";
  const candidate = ["pick", "alternative", "rejected"].includes(node.status);
  const body = candidate  // a ranked trail: its name first, then rank and score
    ? `<div class="a">${esc(node.question)}</div><div class="q">${esc(node.answer)}</div>`
    : `<div class="q">${esc(node.question)}</div><div class="a">${esc(node.answer)}${by}</div>`;
  return `<li><div class="node ${esc(node.status)}">${body}${text}</div>${kids}</li>`;
}

const SHADE = {shaded: "shaded", exposed: "open", mixed: "partly shaded"};

function trailChips(t) {
  const bits = [`${t.length_km} km`, t.difficulty, SHADE[t.surroundings] || t.surroundings, `~${t.est_minutes} min`];
  if (t.shape) bits.push(t.shape === "loop" ? "loop" : "out and back");
  if (t.distance_km != null) bits.push(`${t.distance_km} km away`);
  return bits.map((b) => `<span class="chip">${esc(b)}</span>`).join("");
}

function trailName(t) {
  const safe = typeof t.url === "string" && t.url.startsWith("https://www.openstreetmap.org/");
  return safe ? `<a href="${esc(t.url)}" target="_blank" rel="noopener noreferrer">${esc(t.name)}</a>` : esc(t.name);
}

function upper(text) { const s = String(text || ""); return s.charAt(0).toUpperCase() + s.slice(1); }

// "A moderate hike, about 90 min at walking pace." / "An easy hike, …"; a rest day reads as for a run.
function effortLine(t, hike) {
  if (hike && t.effort !== "rest") {
    return `${/^[aeiou]/i.test(t.effort) ? "An" : "A"} <strong>${esc(t.effort)}</strong> hike, `
      + `about ${esc(t.target_minutes)} min at walking pace.`;
  }
  return `Effort <strong>${esc(t.effort)}</strong>, about ${esc(t.target_minutes)} min.`;
}

// kept: {at, body} when the plan was kept in this browser from an earlier, identical search.
function render(r, note = "", kept = null) {
  const w = r.window;
  const hike = r.activity === "hike";
  const made = kept && new Date(kept.at).toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"});
  const head = `<p class="muted">${esc(niceDay(r.day))} · ${esc(r.location_label)} · planned by ${esc(r.planner)}</p>`
    + (kept ? `<p class="muted kept">The same search as at ${esc(made)}, so this is that plan.
      <button type="button" class="link" id="plan-again">Plan again</button></p>` : "");
  const notes = [note, ...r.notes].filter(Boolean).map((n) => `<p class="note">Note: ${esc(n)}</p>`).join("");
  if (!r.pick && r.no_trails) {
    const choices = r.asked && ["km", "difficulty", "shape", "surroundings"].some((k) => r.asked[k]);
    $("pick-card").innerHTML = `${head}<p class="pick-name">${choices ? "No trail matches your choices" : "No trails nearby"}</p>
      <p>${esc(upper(r.no_trails))}.</p>
      <p class="muted">${choices ? `Try fewer choices,${r.any_time ? "" : " a longer window,"} or trails further away (up to 50 km).`
        : `Try trails further away (up to 50 km), a nearby town, or a ${hike ? "walk" : "run"} from home.`}</p>${notes}`;
  } else if (!r.pick) {
    $("pick-card").innerHTML = `${head}<p class="pick-name">No trail fits</p>
      <p>Only ${esc(w.minutes)} free minutes (${esc(w.start)}–${esc(w.end)}). Consider a short ${hike ? "walk" : "run"} from home.</p>${notes}`;
  } else {
    const others = [...r.alternatives, ...(r.more || [])];
    const list = others.map((t) => `<li>${trailName(t)}<div class="chips">${trailChips(t)}</div></li>`).join("");
    $("pick-card").innerHTML = `${head}<p class="pick-name">${trailName(r.pick)}</p>
      <div class="chips">${trailChips(r.pick)}</div>
      <p>${r.any_time ? "Any time that day." : `Free ${esc(w.start)}–${esc(w.end)} (${esc(w.minutes)} min)${r.calendar ? ", from your calendar" : ""}.`}
        ${effortLine(r.target, hike)}</p>
      ${list ? `<h3>More trails</h3><ol class="suggestions">${list}</ol>` : ""}
      ${notes}`;
  }
  $("tree").innerHTML = r.tree ? treeHtml(r.tree) : "";
  $("tree").querySelectorAll(".more").forEach((btn) => btn.addEventListener("click", () => {
    const open = btn.previousElementSibling.classList.toggle("clamp") === false;
    btn.textContent = open ? "Show less" : "Show more";
  }));
  $("brief-card").classList.toggle("hidden", !r.brief);
  $("brief").innerHTML = miniMarkdown(r.brief);
  $("report").textContent = r.report;
  if (kept) $("plan-again").addEventListener("click", () => runPlan(kept.body, {fresh: true}));
  $("placeholder").classList.add("hidden");
  $("output").classList.remove("hidden");
  $("results").scrollIntoView({behavior: scrollMotion(), block: "start"});   // after drawing, so there's room to scroll
}

// ---------- Where field: suggestions as you type ----------
let placeItems = [], placeActive = -1, placeTimer = null, placeSeq = 0;

function fixedChoices() {
  const out = [];
  if (opts.has_location) out.push({value: SAVED, label: SAVED, detail: "From TRAIL_SCOUT_LOCATION in config.json"});
  out.push({value: DEMO, label: DEMO, detail: "Made-up weather and trails, to try it out"});
  return out;
}

function showPlaces(items, info) {
  const list = $("near-list");
  placeItems = items;
  placeActive = -1;
  const rows = items.map((p, i) => `<li role="option" id="near-opt-${i}" data-i="${i}" aria-selected="false"
    class="${p.sep ? "sep" : ""}">${esc(p.label)}${p.detail ? `<small>${esc(p.detail)}</small>` : ""}</li>`);
  if (info) rows.unshift(`<li class="info" role="presentation">${esc(info)}</li>`);
  list.innerHTML = rows.join("");
  const open = rows.length > 0;
  list.classList.toggle("hidden", !open);
  $("near").setAttribute("aria-expanded", String(open));
}

function hidePlaces() { showPlaces([]); }

function choosePlace(i) {
  const p = placeItems[i];
  if (!p) return;
  $("near").value = p.value;
  showError("");
  hidePlaces();
}

function highlight(i) {
  const rows = $("near-list").querySelectorAll('li[role="option"]');
  if (!rows.length) return;
  placeActive = (i + rows.length) % rows.length;
  rows.forEach((r, n) => r.setAttribute("aria-selected", String(n === placeActive)));
  rows[placeActive].scrollIntoView({block: "nearest"});
  $("near").setAttribute("aria-activedescendant", rows[placeActive].id);
}

async function suggestPlaces() {
  const q = $("near").value.trim();
  if (!q || q === DEMO || q === SAVED) { showPlaces(fixedChoices()); return; }
  if (COORDS.test(q)) { showPlaces([], "Coordinates: used as typed, rounded to about 1 km."); return; }
  if (q.length < 2) { showPlaces([], "Keep typing…"); return; }
  const seq = ++placeSeq;
  showPlaces([], "Searching…");
  try {
    const res = await fetch(`/api/places?q=${encodeURIComponent(q)}`);
    const data = await res.json();
    if (seq !== placeSeq || document.activeElement !== $("near")) return;
    if (!res.ok) { showPlaces(fixedChoices(), detail(data)); return; }
    const found = data.places.map((p) => ({value: p.value, label: p.name, detail: p.detail}));
    const extra = fixedChoices().map((p, i) => ({...p, sep: i === 0 && found.length > 0}));
    showPlaces([...found, ...extra], data.error || (found.length ? "" : `No places match “${q}”.`));
  } catch {
    if (seq === placeSeq) showPlaces(fixedChoices(), "Place search is unavailable.");
  }
}

$("near").addEventListener("focus", suggestPlaces);
$("near").addEventListener("input", () => { clearTimeout(placeTimer); placeTimer = setTimeout(suggestPlaces, 250); });
$("near").addEventListener("blur", () => setTimeout(hidePlaces, 150));
$("near").addEventListener("keydown", (e) => {
  const open = !$("near-list").classList.contains("hidden");
  if (e.key === "ArrowDown") { e.preventDefault(); if (!open) suggestPlaces(); else highlight(placeActive + 1); }
  else if (e.key === "ArrowUp" && open) { e.preventDefault(); highlight(placeActive - 1); }
  else if (e.key === "Enter" && open && placeActive >= 0) { e.preventDefault(); choosePlace(placeActive); }
  else if (e.key === "Escape" && open) { e.preventDefault(); hidePlaces(); }
});
$("near-list").addEventListener("mousedown", (e) => {
  const li = e.target.closest('li[role="option"]');
  if (li) { e.preventDefault(); choosePlace(Number(li.dataset.i)); }
});

// ---------- logging a run or hike ----------
$("log-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("log-error").textContent = ""; $("log-ok").textContent = "";
  const kind = $("log-activity").value === "hike" ? "hike" : "run";
  const trail = $("log-trail").value.trim();
  const minutes = Number($("log-minutes").value);
  const kmText = $("log-km").value.trim();
  if (!trail) { $("log-error").textContent = "Enter the trail's name."; return; }
  if (!Number.isInteger(minutes) || minutes < 1) { $("log-error").textContent = "Enter whole minutes, like 52."; return; }
  if (kmText && !(Number(kmText) >= 0)) { $("log-error").textContent = "Distance must be a number of km."; return; }
  const body = {trail, minutes, effort: $("log-effort").value, notes: $("log-notes").value.trim()};
  if (kind === "hike") body.activity = "hike";
  if (kmText) body.km = Number(kmText);
  if ($("log-day").value) body.day = $("log-day").value;
  $("log-save").disabled = true;   // one save at a time
  try {
    const res = await post("/api/log", body);
    const data = await res.json();
    if (!res.ok) { $("log-error").textContent = detail(data); return; }
    if (opts.public && data.run) {
      store.set(KEYS.runs, [...savedRuns(), data.run].sort((a, b) => a.date.localeCompare(b.date)).slice(-MAX_RUNS));
      showRuns();
    }
    $("log-ok").textContent = data.message + (data.known_trail ? "" : " (a trail TrailScout doesn't know yet)");
    $("log-form").reset();
    $("log-activity").value = kind;    // the next one is likely the same kind
    $("log-day").value = isoDay(new Date());
  } catch {
    $("log-error").textContent = `Could not save the ${kind}. Check your connection and try again.`;
  } finally {
    $("log-save").disabled = false;
  }
});

$("runs-clear").addEventListener("click", () => {
  if (!window.confirm("Delete the runs and hikes saved in this browser? This can't be undone.")) return;
  store.drop(KEYS.runs);
  store.drop(KEYS.plans);             // kept plans were made from them
  showRuns();
  $("log-ok").textContent = "Your saved runs and hikes are deleted.";
});

// ---------- wiring ----------
$("calendar-file").addEventListener("change", (e) => importCalendar([...e.target.files]));
$("calendar-clear").addEventListener("click", removeCalendar);
$("calendar-sample").addEventListener("click", importSample);
$("plan-stop").addEventListener("click", stopPlan);
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && active && !e.defaultPrevented) stopPlan(); });   // not when Esc closed the place list
$("day").addEventListener("change", showCalendar);
$("activity").addEventListener("change", changeActivity);
document.querySelectorAll(".seg-btn").forEach((b) => b.addEventListener("click", () => {
  if ($("activity").value === b.dataset.activity) return;
  $("activity").value = b.dataset.activity;
  changeActivity();
}));
$("more-toggle").addEventListener("click", () => setMore($("more-toggle").getAttribute("aria-expanded") !== "true"));
OPTION_FIELDS.forEach((id) => $(id).addEventListener("change", showMoreCount));
["start", "end"].forEach((id) => $(id).addEventListener("change", keepEndAfterStart));
$("log-activity").addEventListener("change", showLogActivity);
["log-trail", "log-minutes", "log-km"].forEach((id) => $(id).addEventListener("input", () => { $("log-error").textContent = ""; }));
["day", "radius", "near", "effort", "minutes", "km", "start", "end", "difficulty", "shape", "surroundings", "passphrase"]
  .forEach((id) => $(id).addEventListener("input", () => showError("")));

loadOptions().catch(() => { showError("Could not reach the TrailScout server."); $("planners").textContent = ""; });
