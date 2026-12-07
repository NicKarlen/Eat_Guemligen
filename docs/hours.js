// Opening hours: parse the `hours` block of restaurants.json and work out today's state
// in Zurich time (independent of the visitor's time zone). Pure functions, no DOM.

const TZ = "Europe/Zurich";
export const DAYS = ["mo", "di", "mi", "do", "fr", "sa", "so"];
export const DAY_SHORT = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
const DAY_LONG = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"];
const SOON_MIN = 30; // "closes soon" threshold

const toMin = (hm) => {
  const [h, m] = hm.split(":").map(Number);
  return h * 60 + m;
};
const fmtHM = (min) => `${Math.floor(min / 60)}:${String(min % 60).padStart(2, "0")}`;

// { "mo-fr": ["11:00-14:00"], "sa": [...] } -> [[{from, to}], ... 7 days, Monday first]
export function parseWeek(spec) {
  const week = DAYS.map(() => []);
  for (const [range, slots] of Object.entries(spec || {})) {
    const [a, b = a] = range.toLowerCase().split("-");
    const i0 = DAYS.indexOf(a), i1 = DAYS.indexOf(b);
    if (i0 < 0 || i1 < 0) continue;
    for (let i = i0; i <= i1; i++) {
      for (const s of slots) {
        const [f, t] = s.split("-");
        week[i].push({ from: toMin(f), to: toMin(t) });
      }
    }
  }
  week.forEach((d) => d.sort((x, y) => x.from - y.from));
  return week;
}

// ---------------------------------------------------------------- calendar

// Zurich "now" as { iso: "2026-12-07", day: 0..6 (Mon=0), min: minutes since midnight }
export function zurichClock(date = new Date()) {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit",
      hour: "numeric", minute: "numeric", hourCycle: "h23", weekday: "short",
    }).formatToParts(date).map((x) => [x.type, x.value])
  );
  const day = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].indexOf(p.weekday);
  return { iso: `${p.year}-${p.month}-${p.day}`, day, min: Number(p.hour) * 60 + Number(p.minute) };
}

const isoOf = (y, m, d) => new Date(Date.UTC(y, m - 1, d)).toISOString().slice(0, 10);
const addDays = (iso, n) => {
  const [y, m, d] = iso.split("-").map(Number);
  return isoOf(y, m, d + n);
};

// Gregorian Easter Sunday (Meeus/Jones/Butcher)
function easter(y) {
  const a = y % 19, b = Math.floor(y / 100), c = y % 100, d = Math.floor(b / 4), e = b % 4;
  const f = Math.floor((b + 8) / 25), g = Math.floor((b - f + 1) / 3);
  const h = (19 * a + b - d - g + 15) % 30, i = Math.floor(c / 4), k = c % 4;
  const l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
  const month = Math.floor((h + l - 7 * m + 114) / 31), day = ((h + l - 7 * m + 114) % 31) + 1;
  return isoOf(y, month, day);
}

// Public holidays in the canton of Bern
const holidayCache = new Map();
export function holidayName(iso) {
  const y = Number(iso.slice(0, 4));
  if (!holidayCache.has(y)) {
    const e = easter(y);
    holidayCache.set(y, new Map([
      [isoOf(y, 1, 1), "Neujahr"], [isoOf(y, 1, 2), "Berchtoldstag"],
      [addDays(e, -2), "Karfreitag"], [addDays(e, 1), "Ostermontag"],
      [addDays(e, 39), "Auffahrt"], [addDays(e, 50), "Pfingstmontag"],
      [isoOf(y, 8, 1), "Bundesfeier"], [isoOf(y, 12, 25), "Weihnachten"], [isoOf(y, 12, 26), "Stephanstag"],
    ]));
  }
  return holidayCache.get(y).get(iso) || null;
}

const dayOfIso = (iso) => {
  const [y, m, d] = iso.split("-").map(Number);
  return (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;
};

export function formatDate(iso, opts = { day: "numeric", month: "long" }) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Intl.DateTimeFormat("de-CH", { timeZone: "UTC", ...opts }).format(new Date(Date.UTC(y, m - 1, d)));
}

// ---------------------------------------------------------------- state

// Everything the UI needs about one restaurant's hours.
export function hoursInfo(hours) {
  if (!hours) return null;
  const lunch = hours.lunch ? parseWeek(hours.lunch) : null;
  const open = hours.open ? parseWeek(hours.open) : null;
  return {
    raw: hours,
    lunch,
    open,
    main: lunch || open,            // the window the status is about
    isLunch: Boolean(lunch),
    known: Boolean(lunch || open),
  };
}

function closureOn(hours, iso) {
  return (hours.closures || []).find((c) => c.from <= iso && iso <= c.to) || null;
}

// Slots of the main window on a given date, or a reason why there are none.
function slotsOn(info, iso) {
  const closure = closureOn(info.raw, iso);
  if (closure) return { slots: [], closure };
  const holiday = holidayName(iso);
  if (holiday && info.raw.holidays_closed) return { slots: [], holiday };
  if (!info.main) return { slots: [], unknown: true };
  return { slots: info.main[dayOfIso(iso)] };
}

// Next day (after `iso`) with service, as a short phrase: "morgen 11:15", "Di 11:00", "4. Januar"
function nextOpening(info, iso) {
  for (let n = 1; n <= 45; n++) {
    const d = addDays(iso, n);
    const { slots, unknown } = slotsOn(info, d);
    if (unknown) return `am ${formatDate(d)}`;
    if (slots.length) {
      const t = fmtHM(slots[0].from);
      if (n === 1) return `morgen ab ${t}`;
      if (n < 7) return `${DAY_SHORT[dayOfIso(d)]} ab ${t}`;
      return `am ${formatDate(d)}`;
    }
  }
  return null;
}

/**
 * Today's state of a restaurant.
 * kind: open | soon | later | done | closed | holiday | closure | maybe (holiday, unclear) | unknown
 * led:  on | blink | dim | off
 * text: short status for the LED line; sticker: text for the "closed" sticker, if any
 */
export function hoursState(info, clock = zurichClock()) {
  if (!info) return { kind: "unknown", led: "off", text: "" };
  const { slots, closure, holiday, unknown } = slotsOn(info, clock.iso);
  const what = info.isLunch ? "Zmittag" : "Offen";

  if (closure) {
    const back = nextOpening(info, clock.iso);
    return {
      kind: "closure", led: "off", closedToday: true,
      text: `${closure.label} bis ${formatDate(closure.to)}${back ? `, wieder ${back}` : ""}`,
      sticker: closure.sticker || closure.label, short: closure.sticker || closure.label,
    };
  }
  if (holiday) {
    const back = nextOpening(info, clock.iso);
    return { kind: "holiday", led: "off", closedToday: true,
      text: `${holiday}: heute ${info.isLunch ? "kein Zmittag" : "geschlossen"}${back ? `, wieder ${back}` : ""}`,
      sticker: "Feiertag", short: "Feiertag" };
  }
  if (unknown) return { kind: "unknown", led: "off", text: "" };
  const otherHoliday = holidayName(clock.iso);
  if (otherHoliday && slots.length) {
    // public holiday, but we don't know whether this place closes: don't pretend it's open
    return { kind: "maybe", led: "dim", text: `${otherHoliday}: Öffnungszeiten unsicher, bitte auf der Website prüfen`, short: "Feiertag?" };
  }
  if (!slots.length) {
    const back = nextOpening(info, clock.iso);
    return { kind: "closed", led: "off", closedToday: true,
      text: `Heute ${info.isLunch ? "kein Zmittag" : "geschlossen"}${back ? `, wieder ${back}` : ""}`,
      sticker: info.isLunch && !info.open ? "Kein Zmittag" : "Heute zu",
      short: info.isLunch && !info.open ? "kein Zmittag" : "heute zu" };
  }
  const now = clock.min;
  const cur = slots.find((s) => s.from <= now && now < s.to);
  if (cur) {
    const left = cur.to - now;
    if (left <= SOON_MIN) return { kind: "soon", led: "blink", text: `${what} nur noch ${left} Min.`, short: `noch ${left} Min.` };
    return { kind: "open", led: "on", text: `${what} bis ${fmtHM(cur.to)}`, short: `bis ${fmtHM(cur.to)}` };
  }
  const next = slots.find((s) => s.from > now);
  if (next) return { kind: "later", led: "dim", text: `${info.isLunch ? "Zmittag ab" : "Öffnet um"} ${fmtHM(next.from)}`, short: `ab ${fmtHM(next.from)}` };
  const back = nextOpening(info, clock.iso);
  return { kind: "done", led: "off", text: `${info.isLunch ? "Zmittag vorbei" : "Für heute zu"}${back ? `, wieder ${back}` : ""}`, short: "zu" };
}

// Rows for the week board: [{ label, cells: [{ day, dayLong, today, slots: [{ from, to }] }] }]
export function weekRows(info, clock = zurichClock()) {
  if (!info?.known) return [];
  const rows = [];
  const mk = (label, week) => ({
    label,
    cells: week.map((slots, i) => ({
      day: DAY_SHORT[i],
      dayLong: DAY_LONG[i],
      today: i === clock.day,
      slots: slots.map((s) => ({ from: fmtHM(s.from), to: fmtHM(s.to) })),
    })),
  });
  if (info.lunch) rows.push(mk("Zmittag", info.lunch));
  if (info.open) rows.push(mk(info.raw.open_label || (info.lunch ? "Offen" : "Geöffnet"), info.open));
  return rows;
}
