// TrailScout's day and time pickers, in place of the browser's own date and time inputs.
//
// Each picker keeps its value in a hidden input with the field's usual id: the day as YYYY-MM-DD,
// a time as HH:MM. app.js reads, sets and listens to that input as before. The picker redraws
// whenever the value changes, whoever changes it, and fires "input" and "change" when you pick.
//
//   <input type="hidden" id="day" data-picker="date">
//   <input type="hidden" id="start" data-picker="time" data-label="Start after" data-placeholder="Start">
//
// The day picker reads the input's min and max when it opens. The time picker lists only the times
// after the input's min (app.js sets the end's min to the start), with how long each one gives you.
"use strict";

(() => {
  const pad = (n) => String(n).padStart(2, "0");
  const isoOf = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const dateOf = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d, 12); };
  const shift = (iso, days) => { const d = dateOf(iso); d.setDate(d.getDate() + days); return isoOf(d); };
  const monthOf = (iso) => `${iso.slice(0, 8)}01`;
  const today = () => isoOf(new Date());
  const minutesOf = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return h * 60 + m; };
  const clockOf = (t) => `${pad(Math.floor(t / 60))}:${pad(t % 60)}`;
  const touch = matchMedia("(pointer: coarse)").matches;

  // The same day n months on, or the month's last day when it is shorter.
  function addMonths(iso, n) {
    const d = dateOf(iso), day = d.getDate();
    d.setDate(1);
    d.setMonth(d.getMonth() + n);
    d.setDate(Math.min(day, new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate()));
    return isoOf(d);
  }

  // The week starts where the visitor lives: on Sunday in the US, on Monday in most of Europe.
  const WEEK_START = (() => {
    try {
      const locale = new Intl.Locale(navigator.language);
      const info = locale.getWeekInfo?.() ?? locale.weekInfo;
      if (info?.firstDay) return info.firstDay % 7;
    } catch { /* an older browser: Sunday */ }
    return 0;
  })();
  const DAY_NAMES = Array.from({length: 7}, (_, i) => {
    const d = new Date(2026, 11, 13 + ((i + WEEK_START) % 7), 12);   // 13 December 2026 is a Sunday
    return [d.toLocaleDateString(undefined, {weekday: "short"}), d.toLocaleDateString(undefined, {weekday: "long"})];
  });

  const ICONS = {
    calendar: '<svg class="pick-icon" viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><rect x="3" y="4.5" '
      + 'width="14" height="12.5" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M3 8.5h14M7 3v3M13 3v3" '
      + 'stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>',
    clock: '<svg class="pick-icon" viewBox="0 0 20 20" width="16" height="16" aria-hidden="true"><circle cx="10" cy="10" r="7" '
      + 'fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M10 6.2v4l2.6 1.7" fill="none" stroke="currentColor" '
      + 'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    prev: '<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M12 5l-5 5 5 5" fill="none" '
      + 'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    next: '<svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true"><path d="M8 5l5 5-5 5" fill="none" '
      + 'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };

  // Hear every change to a hidden input's value, made by the picker or by app.js.
  const VALUE = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
  function watch(input, redraw) {
    Object.defineProperty(input, "value", {
      configurable: true,
      get() { return VALUE.get.call(this); },
      set(v) { VALUE.set.call(this, v); redraw(); },
    });
  }

  // Set the value as a person would, so the page hears "input" and "change".
  function choose(input, value) {
    if (input.value === value) return;
    input.value = value;
    input.dispatchEvent(new Event("input", {bubbles: true}));
    input.dispatchEvent(new Event("change", {bubbles: true}));
  }

  function wrapInput(input, kind) {
    const wrap = document.createElement("div");
    wrap.className = `picker ${kind}`;
    input.before(wrap);
    wrap.append(input);
    return wrap;
  }

  // One picker open at a time. A press anywhere outside it closes it.
  let shown = null;
  function opening(picker) { if (shown && shown !== picker) shown.close(); shown = picker; }
  function closing(picker) { if (shown === picker) shown = null; }
  document.addEventListener("pointerdown", (e) => { if (shown && !shown.wrap.contains(e.target)) shown.close(); }, true);

  // Open a popup below its field, or above it when the window has room there and not below.
  // Nudge it sideways to keep it on screen.
  function place(wrap, pop) {
    pop.classList.remove("above");
    pop.style.translate = "";
    const field = wrap.getBoundingClientRect(), need = pop.offsetHeight + 20;
    if (window.innerHeight - field.bottom < need && field.top > need) pop.classList.add("above");
    const box = pop.getBoundingClientRect(), edge = document.documentElement.clientWidth - 8;
    if (box.right > edge) pop.style.translate = `${-Math.min(box.right - edge, box.left - 8)}px 0`;
    else if (box.left < 8) pop.style.translate = `${8 - box.left}px 0`;
    if (!pop.classList.contains("above") && window.innerHeight - field.bottom < need) {
      pop.scrollIntoView({block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"});
    }
  }

  // ---------- the day: a month calendar ----------
  function datePicker(input) {
    const wrap = wrapInput(input, "date");
    const id = `${input.id}-pick`;
    const label = document.querySelector(`label[for="${input.id}"]`);
    if (label) { label.htmlFor = id; label.id ||= `${input.id}-label`; }

    const button = document.createElement("button");
    button.type = "button";
    button.id = id;
    button.className = "pick-btn";
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-labelledby", `${label ? `${label.id} ` : ""}${id}-value ${id}-note`);
    button.innerHTML = `<span class="pick-value" id="${id}-value"></span><span class="pick-note" id="${id}-note"></span>${ICONS.calendar}`;

    const pop = document.createElement("div");
    pop.className = "pop cal hidden";
    pop.tabIndex = -1;   // a click on its background keeps the focus inside
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Choose a day");
    wrap.append(button, pop);

    let month = null;   // the month on show, as its first day
    let focus = null;   // the day the keyboard is on
    const isOpen = () => !pop.classList.contains("hidden");
    const inRange = (iso) => !(input.min && iso < input.min) && !(input.max && iso > input.max);
    const clamp = (iso) => (input.min && iso < input.min ? input.min : input.max && iso > input.max ? input.max : iso);
    const cellOf = (iso) => pop.querySelector(`.cal-day[data-day="${iso}"]`);

    function redraw() {
      const value = /^\d{4}-\d{2}-\d{2}$/.test(input.value) ? input.value : "";
      const text = button.querySelector(".pick-value"), note = button.querySelector(".pick-note");
      button.classList.toggle("empty", !value);
      if (!value) { text.textContent = "Pick a day"; note.textContent = ""; return; }
      const d = dateOf(value), now = today();
      const year = d.getFullYear() === new Date().getFullYear() ? {} : {year: "numeric"};
      text.textContent = d.toLocaleDateString(undefined, {weekday: "short", month: "short", day: "numeric", ...year});
      note.textContent = {[now]: "Today", [shift(now, 1)]: "Tomorrow", [shift(now, -1)]: "Yesterday"}[value] ?? "";
    }

    // The day to land on in a month: the chosen day, today, or the month's first day you can pick.
    function landing(first) {
      const m = first.slice(0, 7);
      if (input.value.startsWith(m)) return input.value;
      if (today().startsWith(m)) return clamp(today());
      return clamp(first);
    }

    // Two shortcuts: today and tomorrow, or yesterday and today when the day can't be in the future.
    function shortcuts() {
      const now = today();
      const pairs = input.max && input.max <= now
        ? [[shift(now, -1), "Yesterday"], [now, "Today"]] : [[now, "Today"], [shift(now, 1), "Tomorrow"]];
      return pairs.map(([iso, name]) =>
        `<button type="button" class="cal-quick" data-day="${iso}"${inRange(iso) ? "" : " disabled"}>${name}</button>`).join("");
    }

    // Six weeks always, so the calendar keeps its height from month to month.
    function show(first, slide = 0) {
      month = first;
      const day = dateOf(first);
      day.setDate(1 - ((day.getDay() - WEEK_START + 7) % 7));
      const now = today(), value = input.value, inMonth = first.slice(0, 7);
      let rows = "";
      for (let week = 0; week < 6; week++) {
        let cells = "";
        for (let i = 0; i < 7; i++, day.setDate(day.getDate() + 1)) {
          const iso = isoOf(day);
          cells += `<td class="cal-day${iso.startsWith(inMonth) ? "" : " other"}" data-day="${iso}" tabindex="${iso === focus ? 0 : -1}"`
            + ` aria-label="${day.toLocaleDateString(undefined, {weekday: "long", month: "long", day: "numeric", year: "numeric"})}"`
            + `${iso === value ? ' aria-selected="true"' : ""}${iso === now ? ' aria-current="date"' : ""}`
            + `${inRange(iso) ? "" : ' aria-disabled="true"'}>${day.getDate()}</td>`;
        }
        rows += `<tr>${cells}</tr>`;
      }
      const title = dateOf(first).toLocaleDateString(undefined, {month: "long", year: "numeric"});
      const before = !input.min || shift(first, -1) >= input.min;
      const after = !input.max || addMonths(first, 1) <= input.max;
      pop.innerHTML = `
        <div class="cal-head">
          <button type="button" class="cal-nav" data-step="-1" aria-label="Previous month"${before ? "" : " disabled"}>${ICONS.prev}</button>
          <div class="cal-title" aria-live="polite">${title}</div>
          <button type="button" class="cal-nav" data-step="1" aria-label="Next month"${after ? "" : " disabled"}>${ICONS.next}</button>
        </div>
        <table class="cal-grid${slide > 0 ? " from-right" : slide < 0 ? " from-left" : ""}" role="grid" aria-label="${title}">
          <thead><tr>${DAY_NAMES.map(([short, long]) => `<th scope="col" abbr="${long}">${short}</th>`).join("")}</tr></thead>
          <tbody>${rows}</tbody>
        </table>
        <div class="cal-foot">${shortcuts()}</div>`;
    }

    function moveTo(iso) {
      focus = clamp(iso);
      const m = monthOf(focus);
      if (m !== month) show(m, m > month ? 1 : -1);
      else pop.querySelectorAll(".cal-day").forEach((c) => { c.tabIndex = c.dataset.day === focus ? 0 : -1; });
      cellOf(focus)?.focus();
    }

    function open() {
      opening(api);
      focus = clamp(input.value || today());
      show(monthOf(focus));
      pop.classList.remove("hidden");
      button.setAttribute("aria-expanded", "true");
      place(wrap, pop);
      cellOf(focus)?.focus({preventScroll: true});
    }

    function close() {
      if (!isOpen()) return;
      pop.classList.add("hidden");
      button.setAttribute("aria-expanded", "false");
      closing(api);
    }

    function pick(iso) {
      if (!inRange(iso)) return;
      choose(input, iso);
      close();
      button.focus();
    }

    const api = {wrap, close};
    button.addEventListener("click", () => (isOpen() ? close() : open()));
    button.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); open(); }
    });
    // A click anywhere in the bar's Day field opens it, not only on the date.
    const field = wrap.closest(".field");
    field?.addEventListener("click", (e) => { if (e.target === field) button.click(); });

    pop.addEventListener("click", (e) => {
      const nav = e.target.closest(".cal-nav");
      if (nav) {
        const step = Number(nav.dataset.step), first = addMonths(month, step);
        focus = landing(first);
        show(first, step);
        const same = pop.querySelector(`.cal-nav[data-step="${step}"]`);
        (same.disabled ? cellOf(focus) : same)?.focus();
        return;
      }
      const day = e.target.closest("[data-day]");
      if (day && !day.disabled && day.getAttribute("aria-disabled") !== "true") pick(day.dataset.day);
    });

    pop.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); close(); button.focus(); return; }   // not a stop for a running plan
      const cell = e.target.closest?.(".cal-day");
      if (!cell) return;
      const iso = cell.dataset.day, weekday = (dateOf(iso).getDay() - WEEK_START + 7) % 7;
      const steps = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7, Home: -weekday, End: 6 - weekday};
      if (e.key in steps) moveTo(shift(iso, steps[e.key]));
      else if (e.key === "PageUp" || e.key === "PageDown") moveTo(addMonths(iso, (e.key === "PageUp" ? -1 : 1) * (e.shiftKey ? 12 : 1)));
      else if (e.key === "Enter" || e.key === " ") pick(iso);
      else return;
      e.preventDefault();
    });

    // Tabbing out closes it. A click elsewhere does too (above), Safari's included, where buttons take no focus.
    wrap.addEventListener("focusout", (e) => { if (e.relatedTarget && !wrap.contains(e.relatedTarget)) close(); });

    watch(input, redraw);
    redraw();
  }

  // ---------- a time: a list you can also type into ----------
  // Every 15 minutes with a mouse, where typing is quick; every 5 on a touch screen, where it isn't.
  const STEP = touch ? 5 : 15;

  // "8", "830", "8:30", "8.30", "20h15", "8:30 pm" or "8pm" as HH:MM; null when it isn't a time.
  function parseTime(text) {
    let s = text.trim().toLowerCase().replace(/\s+/g, "");
    const half = s.match(/([ap])\.?m?\.?$/);
    if (half) s = s.slice(0, half.index);
    const m = s.match(/^(\d{1,2})(?:[:.h]?(\d{2}))?$/);
    if (!m) return null;
    let h = Number(m[1]);
    const min = Number(m[2] ?? 0);
    if (half) {
      if (h < 1 || h > 12) return null;
      h = (h % 12) + (half[1] === "p" ? 12 : 0);
    }
    return h > 23 || min > 59 ? null : clockOf(h * 60 + min);
  }

  // The time half-typed text points at: "8" is 08:00, "83" is 08:30, "8:4" is 08:40.
  const guessTime = (text) => parseTime(text) ?? parseTime(`${text}0`) ?? parseTime(`${text}00`);

  function lasting(minutes) {
    const h = Math.floor(minutes / 60), m = minutes % 60;
    return h ? `${h} h${m ? ` ${m} min` : ""}` : `${m} min`;
  }

  function timePicker(input) {
    const wrap = wrapInput(input, "time");
    const id = `${input.id}-pick`;
    const name = input.dataset.label || "Time";

    const field = document.createElement("input");
    Object.assign(field, {type: "text", id, className: "pick-text", autocomplete: "off", spellcheck: false,
      placeholder: input.dataset.placeholder || "", title: name});
    field.inputMode = touch ? "none" : "text";   // on a phone the list is the picker: no keyboard over it
    for (const [key, value] of Object.entries({role: "combobox", "aria-label": name, "aria-autocomplete": "list",
      "aria-expanded": "false", "aria-controls": `${id}-list`})) field.setAttribute(key, value);

    const list = document.createElement("ul");
    list.id = `${id}-list`;
    list.className = "pop time-list hidden";
    list.tabIndex = -1;   // Chrome would otherwise tab to it, as it scrolls, just as it closes
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", name);
    wrap.append(field);
    wrap.insertAdjacentHTML("beforeend", ICONS.clock);
    wrap.append(list);

    let rows = [];
    let active = -1;
    let typed = false;   // the field holds typing not yet taken as the value
    const isOpen = () => !list.classList.contains("hidden");

    function redraw() { if (!typed) field.value = input.value; }

    function build() {
      // The start lists the day on the clock's steps. The end lists only times after the start, counted
      // from it, so each one gives a round length: 08:47 (15 min), 09:02 (30 min) after an 08:32 start.
      const after = input.min ? minutesOf(input.min) : null;
      const times = [];
      for (let t = after === null ? 0 : after + STEP; t < 24 * 60; t += STEP) times.push(t);
      if (input.value) {
        const own = minutesOf(input.value);   // a typed time between the steps, like 08:32, is listed too
        if (!times.includes(own) && (after === null || own > after)) times.push(own);
      }
      times.sort((a, b) => a - b);
      const html = [`<li role="option" id="${id}-opt-0" data-value="" class="clear" aria-selected="${!input.value}">`
        + `${input.dataset.clear || "Clear"}</li>`];
      times.forEach((t, i) => {
        const value = clockOf(t);
        html.push(`<li role="option" id="${id}-opt-${i + 1}" data-value="${value}" aria-selected="${value === input.value}">`
          + `<span>${value}</span>${after === null ? "" : `<small>${lasting(t - after)}</small>`}</li>`);
      });
      list.innerHTML = html.join("");
      rows = [...list.children];
      active = -1;
    }

    const indexAtOrAfter = (hhmm) => {
      const i = rows.findIndex((r) => r.dataset.value && r.dataset.value >= hhmm);
      return i < 0 ? rows.length - 1 : i;
    };

    function scrollTo(i, how) {
      const row = rows[i];
      if (!row) return;
      if (how === "top") { list.scrollTop = Math.max(0, row.offsetTop - row.offsetHeight * 1.5); return; }
      if (how === "centre") { list.scrollTop = row.offsetTop - (list.clientHeight - row.offsetHeight) / 2; return; }
      const top = row.offsetTop - 6, bottom = row.offsetTop + row.offsetHeight + 6;
      if (top < list.scrollTop) list.scrollTop = top;
      else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
    }

    function highlight(i, how = "nearest") {
      rows[active]?.classList.remove("active");
      active = i;
      if (!rows[i]) { field.removeAttribute("aria-activedescendant"); return; }
      rows[i].classList.add("active");
      field.setAttribute("aria-activedescendant", rows[i].id);
      scrollTo(i, how);
    }

    function open() {
      if (isOpen()) return;
      opening(api);
      build();
      list.classList.remove("hidden");
      field.setAttribute("aria-expanded", "true");
      place(wrap, list);
      const chosen = rows.findIndex((r) => r.dataset.value && r.dataset.value === input.value);
      if (chosen > 0) highlight(chosen, "centre");
      else if (input.min) list.scrollTop = 0;                 // the end: the first times after the start
      else scrollTo(indexAtOrAfter("06:00"), "top");          // the start: from early morning
    }

    // Take what was typed: a time, or nothing to clear it. Anything else goes back to the last value.
    function takeTyped() {
      if (!typed) return true;
      const text = field.value.trim(), value = text ? parseTime(text) : "";
      if (value === null) return false;
      typed = false;
      choose(input, value);
      field.value = input.value;
      return true;
    }

    function close() {
      if (!takeTyped()) { typed = false; field.value = input.value; }
      if (!isOpen()) return;
      list.classList.add("hidden");
      field.setAttribute("aria-expanded", "false");
      field.removeAttribute("aria-activedescendant");
      closing(api);
    }

    function pick(value) {
      typed = false;
      choose(input, value);
      field.value = input.value;
      close();
    }

    function refuse() {   // not a time: a short shake, and the field keeps the text to fix
      field.classList.remove("bad");
      void field.offsetWidth;
      field.classList.add("bad");
    }

    const api = {wrap, close};
    field.addEventListener("click", open);
    field.addEventListener("blur", close);   // the list never takes the focus (below), so this is leaving the picker
    field.addEventListener("input", () => {
      typed = true;
      field.classList.remove("bad");
      open();
      const guess = guessTime(field.value);
      if (guess) highlight(indexAtOrAfter(guess), "centre");
      else highlight(-1);
    });
    field.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "PageDown" || e.key === "PageUp") {
        e.preventDefault();
        if (!isOpen()) { open(); return; }
        const step = {ArrowDown: 1, ArrowUp: -1, PageDown: 60 / STEP, PageUp: -60 / STEP}[e.key];
        // The first press lands on the typed or chosen time, else 06:00 (the start) or the first time listed (the end).
        const next = active >= 0 ? Math.min(rows.length - 1, Math.max(0, active + step))
          : indexAtOrAfter(guessTime(field.value) || input.value || (input.min ? "" : "06:00"));
        highlight(next);
        typed = false;
        field.value = rows[next].dataset.value;   // shows what Enter will take; Escape puts the value back
      } else if (e.key === "Enter") {
        const wasOpen = isOpen();
        if (wasOpen && active >= 0 && !typed) { e.preventDefault(); pick(rows[active].dataset.value); return; }
        if (!takeTyped()) { e.preventDefault(); refuse(); return; }
        if (wasOpen) { e.preventDefault(); close(); }   // with the list closed, Enter plans as usual
      } else if (e.key === "Escape" && isOpen()) {
        e.preventDefault();   // not a stop for a running plan
        typed = false;
        field.value = input.value;
        field.classList.remove("bad");
        close();
      }
    });
    list.addEventListener("mousedown", (e) => e.preventDefault());   // keep the focus in the field
    list.addEventListener("click", (e) => {
      const row = e.target.closest("li[role=option]");
      if (row) pick(row.dataset.value);
    });

    watch(input, redraw);
    redraw();
  }

  document.querySelectorAll('input[data-picker="date"]').forEach(datePicker);
  document.querySelectorAll('input[data-picker="time"]').forEach(timePicker);
})();
