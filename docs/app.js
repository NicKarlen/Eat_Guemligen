// Zmittag in Gümligen — static frontend, reads data/restaurants.json + data/menus.json.

const TZ = "Europe/Zurich";
const CHEAP = 15;
const FAV_KEY = "eg:favs";
const MOBILE = window.matchMedia("(max-width: 900px)");
const REDUCED_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)");

const $ = (sel, root = document) => root.querySelector(sel);

const state = {
  restaurants: [],
  menus: null,
  filters: new Set(),
  favs: new Set(JSON.parse(localStorage.getItem(FAV_KEY) || "[]")),
  zoom: 1,
};

// ------------------------------------------------------------------ helpers

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function todayISO() {
  // en-CA formats as YYYY-MM-DD
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ }).format(new Date());
}

function formatDay(iso, opts) {
  const [y, m, d] = iso.split("-").map(Number);
  return new Intl.DateTimeFormat("de-CH", { timeZone: "UTC", ...opts }).format(new Date(Date.UTC(y, m - 1, d)));
}

function formatTime(isoDateTime) {
  return new Intl.DateTimeFormat("de-CH", { timeZone: TZ, hour: "2-digit", minute: "2-digit" }).format(new Date(isoDateTime));
}

function safeUrl(url) {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : "";
  } catch {
    return "";
  }
}

const ICON = {
  star: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1-4.4-4.3 6.1-.9z"/></svg>',
  share: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 15V3M7 8l5-5 5 5M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>',
  out: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/></svg>',
};

// ------------------------------------------------------------------ data

async function load() {
  const [r, m] = await Promise.all([
    fetch("data/restaurants.json", { cache: "no-cache" }).then((res) => res.json()),
    fetch("data/menus.json", { cache: "no-cache" }).then((res) => (res.ok ? res.json() : null)).catch(() => null),
  ]);
  state.restaurants = r.restaurants;
  state.menus = m;
}

function entryFor(id) {
  return state.menus?.restaurants?.[id] || { status: "unknown" };
}

function visibleDishes(entry) {
  let items = entry.items || [];
  if (state.filters.has("vegi")) items = items.filter((i) => i.vegi);
  if (state.filters.has("cheap")) items = items.filter((i) => i.price && Number(i.price) <= CHEAP);
  return items;
}

// ------------------------------------------------------------------ header

function renderStatus() {
  const el = $("#status");
  const m = state.menus;
  if (!m) {
    el.innerHTML = '<span class="warn">Die Menüdaten konnten nicht geladen werden.</span> Bitte später nochmals versuchen.';
    return;
  }
  const withMenu = Object.values(m.restaurants).filter((e) => e.status === "ok").length;
  const total = state.restaurants.length;
  const age = dataAgeDays();

  // the longer explanation for other days lives in Fino's note above the list (staleNoteHTML)
  if (age === 0) {
    el.innerHTML = `<strong>${withMenu} von ${total} Restaurants</strong> haben heute ein Tagesmenü online. Aktualisiert um ${formatTime(m.generated_at)}.`;
  } else if (age < 0) {
    el.innerHTML = `<span class="warn">Vorschau:</span> ${dataDayPhrase()}.`;
  } else {
    el.innerHTML = `<span class="warn">Nicht von heute:</span> ${dataDayPhrase()}.`;
  }
}

// Zurich wall clock as parts, so the logic doesn't depend on the visitor's time zone
function zurichNow() {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", { timeZone: TZ, weekday: "short", hour: "numeric", minute: "numeric", hourCycle: "h23" })
      .formatToParts(new Date())
      .map((p) => [p.type, p.value])
  );
  return { weekday: parts.weekday, minutes: Number(parts.hour) * 60 + Number(parts.minute) };
}

// When the job on the home computer runs (keep in sync with scraper/install_windows_task.ps1).
const RUNS = ["6:00", "8:30", "10:30"];
const toMin = (hm) => hm.split(":").reduce((h, m) => Number(h) * 60 + Number(m));

// The next scheduled run later today, e.g. "8:30", or null after the last one / on weekends.
function nextRun() {
  if (isWeekend()) return null;
  const { minutes } = zurichNow();
  // small grace period: a run takes a few minutes before the data is online
  const next = RUNS.find((hm) => toMin(hm) + 10 > minutes);
  return next ? next.replace(":00", "") : null; // "6" / "8:30", read as "um 6 Uhr"
}

function isWeekend() {
  const { weekday } = zurichNow();
  return weekday === "Sat" || weekday === "Sun";
}

// How many days old the data is: 0 today, 1 yesterday, -1 tomorrow (e.g. a test run).
function dataAgeDays() {
  const toUTC = (iso) => Date.UTC(...iso.split("-").map((n, i) => Number(n) - (i === 1 ? 1 : 0)));
  return Math.round((toUTC(todayISO()) - toUTC(state.menus.date)) / 86_400_000);
}

// "Menüs von gestern (Mittwoch, 25. November)" / "Menüs vom Freitag, 27. November" / "Menüs von morgen, …"
function dataDayPhrase() {
  const age = dataAgeDays();
  const day = esc(formatDay(state.menus.date, { weekday: "long", day: "numeric", month: "long" }));
  if (age === 1) return `Menüs von gestern (${day})`;
  if (age === -1) return `Menüs von morgen (${day})`;
  return `Menüs vom ${day}`;
}

// Fino appears as a sticker beside short notes; the pose matches the situation.
function finoNote(pose, title, text, extra = "") {
  return `
    <div class="plate fino-note">
      <img class="sticker" src="assets/fino/${pose}.webp" width="420" height="400" alt="">
      <div><strong>${title}</strong><p>${text}</p>${extra}</div>
    </div>`;
}

function staleNoteHTML() {
  if (!state.menus) return "";
  const age = dataAgeDays();
  if (age === 0) return "";
  const shown = dataDayPhrase();

  if (age < 0) {
    return finoNote("servieren", "Fino ist schon bei morgen.",
      `Unten stehen bereits die ${shown}, nicht die von heute.`);
  }
  if (isWeekend()) {
    return finoNote("essen", "Wochenende, Fino hat frei.",
      `Die meisten Kantinen haben zu. Unten stehen die ${shown}.`);
  }
  // Weekday: as long as a scheduled run is still ahead, the menus may simply not be there yet.
  const next = nextRun();
  if (next) {
    const when = next === RUNS[0].replace(":00", "")
      ? `Die Menüs von heute kommen um ${next} Uhr.`
      : `Die Menüs von heute sind noch nicht da, Fino versucht es um ${next} Uhr nochmals.`;
    return finoNote("kochen", "Fino kocht noch.", `${when} Bis dahin stehen unten die ${shown}.`);
  }
  return finoNote("kochen", "Heute fehlen die frischen Menüs.",
    `Das Update von heute Morgen hat nicht geklappt. Unten stehen die ${shown}. Im Zweifel gilt die Website des Restaurants.`);
}

// For a restaurant without menu today: say when Fino looks again, if he still will.
function retryHint() {
  if (!state.menus || dataAgeDays() !== 0) return "";
  const next = nextRun();
  return next ? ` Fino schaut um ${next} Uhr nochmals nach.` : "";
}

function renderFlaps() {
  const board = $("#flapboard");
  const iso = state.menus?.date || todayISO();
  const wd = formatDay(iso, { weekday: "short" }).replace(".", "");
  const d = iso.slice(8, 10);
  const mon = formatDay(iso, { month: "short" }).replace(".", "").slice(0, 3);
  const groups = [wd, d, mon];
  board.setAttribute("aria-label", formatDay(iso, { weekday: "long", day: "numeric", month: "long" }));
  board.innerHTML = groups
    .map((g) => `<div class="flap-group" aria-hidden="true">${[...g].map((c) => `<span class="flap" data-c="${esc(c)}"></span>`).join("")}</div>`)
    .join("");

  const flaps = [...board.querySelectorAll(".flap")];
  if (REDUCED_MOTION.matches) {
    flaps.forEach((f) => (f.textContent = f.dataset.c));
    return;
  }
  // One orchestrated moment: each tile clatters through characters, then settles.
  const ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
  flaps.forEach((f, i) => {
    const target = f.dataset.c;
    const isDigit = /\d/.test(target);
    const pool = isDigit ? "0123456789" : ALPHA;
    let steps = 6 + i * 2;
    const tick = () => {
      f.classList.remove("tick");
      void f.offsetWidth;
      f.classList.add("tick");
      if (steps-- <= 0) {
        f.textContent = target;
        return;
      }
      f.textContent = pool[Math.floor(Math.random() * pool.length)];
      setTimeout(tick, 55);
    };
    setTimeout(tick, 120 + i * 30);
  });
}

// ------------------------------------------------------------------ modules

function moduleHTML(r, { inSheet = false } = {}) {
  const entry = entryFor(r.id);
  const fav = state.favs.has(r.id);
  const site = safeUrl(r.website);
  const dishes = visibleDishes(entry);
  const quiet = entry.status !== "ok";

  const tools = `
    <div class="tools">
      <button class="key tool" type="button" data-act="fav" data-id="${r.id}" aria-pressed="${fav}" aria-label="${fav ? "Von der Merkliste entfernen" : "Auf die Merkliste"}" title="Merkliste">${ICON.star}</button>
      <button class="key tool" type="button" data-act="share" data-id="${r.id}" aria-label="Link teilen" title="Link teilen">${ICON.share}</button>
      ${site ? `<a class="key tool" href="${esc(site)}" target="_blank" rel="noopener" aria-label="Website von ${esc(r.name)}" title="Website">${ICON.out}</a>` : ""}
    </div>`;

  let body = "";
  if (entry.status === "ok") {
    body = `<ul class="dishes">${dishes
      .map(
        (d) => `
      <li class="dish">
        <div class="dish-meta">${d.category ? `<span>${esc(d.category)}</span>` : ""}${d.vegi ? '<span class="veg">Vegi</span>' : ""}</div>
        <div class="dish-line">
          <span class="dish-name">${esc(d.name)}</span>
          ${d.price ? `<span class="leader" aria-hidden="true"></span><span class="price"><span class="sr">CHF </span>${esc(d.price)}</span>` : ""}
        </div>
        ${d.description ? `<p class="dish-desc">${esc(d.description)}</p>` : ""}
      </li>`
      )
      .join("")}</ul>`;
  } else {
    const retry = retryHint(); // while a later run is still due, nothing is final yet
    const msg = {
      no_menu_today: retry ? "Noch kein Tagesmenü auf der Website." : "Heute kein Tagesmenü auf der Website gefunden.",
      fetch_failed: retry ? "Die Website war bisher nicht erreichbar." : "Die Website war heute Morgen nicht erreichbar.",
      extract_failed: retry ? "Das Menü konnte bisher nicht gelesen werden." : "Das Menü konnte heute nicht gelesen werden.",
    }[entry.status] || "Kein Tagesmenü verfügbar.";
    body = `<p class="module-note">${msg}${retry} ${site ? `<a href="${esc(site)}" target="_blank" rel="noopener">Auf der Website nachsehen</a>` : ""}</p>`;
  }

  return `
    <article class="plate module${quiet ? " quiet" : ""}" ${inSheet ? "" : `id="r-${r.id}"`} data-id="${r.id}">
      <div class="module-head">
        <h2 class="module-name"><button type="button" data-act="locate" data-id="${r.id}" title="Auf der Karte zeigen">${esc(r.name)}</button>${r.subtitle ? `<span class="module-sub">${esc(r.subtitle)}</span>` : ""}</h2>
        ${tools}
      </div>
      ${body}
    </article>`;
}

function othersHTML(list) {
  if (!list.length) return "";
  return `
    <aside class="plate module others">
      <h2>Ohne Tagesmenü online</h2>
      <p>Diese Restaurants veröffentlichen kein Tagesmenü. Ein Blick auf die Website lohnt sich trotzdem.</p>
      <ul>${list
        .map((r) => {
          const site = safeUrl(r.website);
          return `<li><a class="key" href="${esc(site || "#")}" target="_blank" rel="noopener" data-id="${r.id}">${esc(r.name)}</a></li>`;
        })
        .join("")}</ul>
    </aside>`;
}

function renderModules() {
  const el = $("#modules");
  const byName = (a, b) => a.name.localeCompare(b.name, "de");
  // Merkliste first, then restaurants with a priority (SV UBS, SV HACO), then alphabetical
  const prio = (r) => r.priority ?? Infinity;
  const favFirst = (a, b) =>
    (state.favs.has(b.id) - state.favs.has(a.id)) || (prio(a) - prio(b)) || byName(a, b);

  const withMenu = [], withoutToday = [], noSource = [];
  for (const r of state.restaurants) {
    const s = entryFor(r.id).status;
    if (s === "ok") withMenu.push(r);
    else if (s === "no_source" || r.source?.type === "none") noSource.push(r);
    else withoutToday.push(r);
  }

  const filtering = state.filters.size > 0;
  let shown = withMenu.filter((r) => !state.filters.has("fav") || state.favs.has(r.id));
  if (state.filters.has("vegi") || state.filters.has("cheap")) shown = shown.filter((r) => visibleDishes(entryFor(r.id)).length);
  shown.sort(favFirst);

  let html = shown.map((r) => moduleHTML(r)).join("");

  if (!shown.length && state.menus) {
    html = filtering
      ? finoNote("servieren", "Nichts gefunden.", "Fino hat unter jeder Glocke nachgeschaut: Kein Gericht passt zu allen gewählten Filtern.",
          '<button class="key" type="button" data-act="clear">Filter zurücksetzen</button>')
      : finoNote("kochen", "Heute noch keine Menüs.", `Kein Restaurant hat bisher ein Tagesmenü online.${retryHint() || " Die Daten werden an Werktagen um 6, 8:30 und 10:30 Uhr aktualisiert."}`);
  } else if (!filtering) {
    html = staleNoteHTML() + html;
  }
  if (!filtering) html += withoutToday.sort(favFirst).map((r) => moduleHTML(r)).join("");
  // Restaurants without any online menu: under the map on desktop (next to their grey pins),
  // at the end of the list on mobile, where the map is a separate view.
  const others = filtering ? "" : othersHTML(noSource.sort(byName));
  if (MOBILE.matches) html += others;
  $("#aside").innerHTML = MOBILE.matches ? "" : others;
  el.innerHTML = html;
  updatePinsDim(new Set(shown.map((r) => r.id)), filtering);
}

// ------------------------------------------------------------------ map

function renderPins() {
  const canvas = $("#canvas");
  canvas.querySelectorAll(".pin").forEach((p) => p.remove());
  for (const r of state.restaurants) {
    const has = entryFor(r.id).status === "ok";
    const pin = document.createElement("button");
    pin.type = "button";
    pin.className = `pin${has ? "" : " off"}${r.map.x > 72 ? " flip" : ""}`;
    pin.style.left = `${r.map.x}%`;
    pin.style.top = `${r.map.y}%`;
    pin.dataset.id = r.id;
    pin.setAttribute("aria-label", `${r.name}${has ? "" : ", kein Tagesmenü"}`);
    pin.innerHTML = `<span class="pin-dot" aria-hidden="true"></span><span class="pin-label">${esc(r.pin || r.name)}</span>`;
    canvas.appendChild(pin);
  }
}

function updatePinsDim(shownIds, filtering) {
  document.querySelectorAll(".pin").forEach((p) => p.classList.toggle("dim", filtering && !shownIds.has(p.dataset.id)));
}

function setActivePin(id) {
  document.querySelectorAll(".pin").forEach((p) => p.classList.toggle("active", p.dataset.id === id));
}

function centerOn(id, smooth = true) {
  const r = state.restaurants.find((x) => x.id === id);
  if (!r) return;
  const screen = $("#screen");
  const canvas = $("#canvas");
  const left = (r.map.x / 100) * canvas.offsetWidth - screen.clientWidth / 2;
  const top = (r.map.y / 100) * canvas.offsetHeight - screen.clientHeight / 2;
  screen.scrollTo({ left, top, behavior: smooth && !REDUCED_MOTION.matches ? "smooth" : "auto" });
}

function centerOnCluster() {
  const pts = state.restaurants.filter((r) => entryFor(r.id).status === "ok").map((r) => r.map);
  if (!pts.length) return;
  const screen = $("#screen");
  const canvas = $("#canvas");
  const x = pts.reduce((s, p) => s + p.x, 0) / pts.length;
  screen.scrollLeft = (x / 100) * canvas.offsetWidth - screen.clientWidth / 2;
  screen.scrollTop = (canvas.offsetHeight - screen.clientHeight) / 2;
}

function setZoom(z) {
  const screen = $("#screen");
  const canvas = $("#canvas");
  // keep the point in the middle of the screen fixed while zooming
  const cx = (screen.scrollLeft + screen.clientWidth / 2) / canvas.offsetWidth;
  const cy = (screen.scrollTop + screen.clientHeight / 2) / canvas.offsetHeight;
  state.zoom = Math.min(2.5, Math.max(1, z));
  canvas.style.setProperty("--zoom", state.zoom);
  screen.scrollLeft = cx * canvas.offsetWidth - screen.clientWidth / 2;
  screen.scrollTop = cy * canvas.offsetHeight - screen.clientHeight / 2;
  $("#zoomOut").disabled = state.zoom <= 1;
  $("#zoomIn").disabled = state.zoom >= 2.5;
}

function enableDragPan() {
  const screen = $("#screen");
  let drag = null;
  screen.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "mouse" || e.button !== 0) return; // touch scrolls natively
    drag = { x: e.clientX, y: e.clientY, l: screen.scrollLeft, t: screen.scrollTop, moved: false };
  });
  window.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    drag.moved = true;
    screen.classList.add("dragging");
    screen.scrollLeft = drag.l - dx;
    screen.scrollTop = drag.t - dy;
  });
  window.addEventListener("pointerup", () => {
    if (drag?.moved) {
      // swallow the click that ends a drag so it doesn't open a pin
      screen.addEventListener("click", (ev) => ev.stopPropagation(), { capture: true, once: true });
    }
    drag = null;
    screen.classList.remove("dragging");
  });
}

// ------------------------------------------------------------------ interactions

function selectRestaurant(id, { from } = {}) {
  setActivePin(id);
  if (MOBILE.matches) {
    if (from === "pin") openSheet(id);
    else {
      setView("map");
      requestAnimationFrame(() => centerOn(id, false));
    }
    return;
  }
  if (from === "pin") {
    const mod = document.getElementById(`r-${id}`);
    if (mod) {
      mod.scrollIntoView({ behavior: REDUCED_MOTION.matches ? "auto" : "smooth", block: "start" });
      flash(mod);
    } else {
      openSheet(id); // filtered out or a restaurant without menu
    }
  } else {
    centerOn(id);
  }
}

function flash(el) {
  el.classList.remove("flash");
  void el.offsetWidth;
  el.classList.add("flash");
}

function openSheet(id) {
  const r = state.restaurants.find((x) => x.id === id);
  if (!r) return;
  $("#sheetContent").innerHTML = moduleHTML(r, { inSheet: true });
  $("#sheet").hidden = false;
  $(".sheet-close").focus();
}

function closeSheet() {
  $("#sheet").hidden = true;
  setActivePin(null);
}

function measureTop() {
  // header height incl. its top padding, used to size the mobile map screen
  const top = $(".top");
  document.documentElement.style.setProperty("--top-h", `${top.getBoundingClientRect().bottom + window.scrollY}px`);
}

function setView(view) {
  window.scrollTo({ top: 0 });
  measureTop();
  $("#deck").dataset.view = view;
  document.querySelectorAll(".switch .key").forEach((k) => k.setAttribute("aria-pressed", String(k.dataset.view === view)));
  if (view === "map") requestAnimationFrame(() => (state.zoom === 1 ? centerOnCluster() : null));
}

async function share(id, btn) {
  const r = state.restaurants.find((x) => x.id === id);
  const url = `${location.origin}${location.pathname}?r=${encodeURIComponent(id)}`;
  if (navigator.share && MOBILE.matches) {
    try {
      await navigator.share({ title: `${r.name}: Zmittag in Gümligen`, url });
    } catch { /* user cancelled */ }
    return;
  }
  try {
    await navigator.clipboard.writeText(url);
    const old = btn.innerHTML;
    btn.innerHTML = ICON.check;
    btn.classList.add("done");
    btn.setAttribute("aria-label", "Link kopiert");
    setTimeout(() => {
      btn.innerHTML = old;
      btn.classList.remove("done");
      btn.setAttribute("aria-label", "Link teilen");
    }, 1800);
  } catch {
    prompt("Link kopieren:", url);
  }
}

function toggleFav(id) {
  state.favs.has(id) ? state.favs.delete(id) : state.favs.add(id);
  localStorage.setItem(FAV_KEY, JSON.stringify([...state.favs]));
  renderModules();
  if (!$("#sheet").hidden) openSheet(id);
}

function bindEvents() {
  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-act], [data-filter], .switch [data-view], .pin, [data-close]");
    if (!t) return;
    if (t.matches("[data-close]")) return closeSheet();
    if (t.classList.contains("pin")) return selectRestaurant(t.dataset.id, { from: "pin" });
    if (t.dataset.filter) {
      const f = t.dataset.filter;
      state.filters.has(f) ? state.filters.delete(f) : state.filters.add(f);
      t.setAttribute("aria-pressed", String(state.filters.has(f)));
      return renderModules();
    }
    if (t.dataset.view) return setView(t.dataset.view);
    const { act, id } = t.dataset;
    if (act === "fav") toggleFav(id);
    else if (act === "share") share(id, t);
    else if (act === "locate") {
      closeSheet();
      selectRestaurant(id, { from: "list" });
    } else if (act === "clear") {
      state.filters.clear();
      document.querySelectorAll("[data-filter]").forEach((k) => k.setAttribute("aria-pressed", "false"));
      renderModules();
    }
  });

  // desktop: hovering a module lights up its pin
  const modules = $("#modules");
  modules.addEventListener("pointerover", (e) => {
    if (MOBILE.matches || e.pointerType !== "mouse") return;
    const mod = e.target.closest(".module[data-id]");
    if (mod) setActivePin(mod.dataset.id);
  });
  modules.addEventListener("pointerleave", () => !MOBILE.matches && setActivePin(null));

  document.addEventListener("keydown", (e) => e.key === "Escape" && !$("#sheet").hidden && closeSheet());
  $("#zoomIn").addEventListener("click", () => setZoom(state.zoom + 0.5));
  $("#zoomOut").addEventListener("click", () => setZoom(state.zoom - 0.5));
  enableDragPan();

  measureTop();
  document.fonts?.ready.then(measureTop); // the web font changes the header height
  window.addEventListener("resize", measureTop);
  MOBILE.addEventListener("change", () => {
    closeSheet();
    renderModules();
    setZoom(1);
  });
}

// ?r=mattenhof or legacy ?r=8 from the old site
function handleDeepLink() {
  const raw = new URLSearchParams(location.search).get("r");
  if (!raw) return;
  const r = state.restaurants.find((x) => x.id === raw || String(x.legacy_id) === raw);
  if (!r) return;
  const mod = document.getElementById(`r-${r.id}`);
  setActivePin(r.id);
  centerOn(r.id, false);
  if (mod) {
    mod.scrollIntoView({ block: "start" });
    flash(mod);
  } else {
    openSheet(r.id);
  }
  history.replaceState(null, "", location.pathname);
}

// ------------------------------------------------------------------ boot

async function main() {
  bindEvents();
  try {
    await load();
  } catch (err) {
    console.error(err);
    $("#status").innerHTML = '<span class="warn">Die Seite konnte nicht geladen werden.</span> Bitte neu laden.';
    return;
  }
  renderFlaps();
  renderStatus();
  renderPins();
  renderModules();
  const img = $("#canvas img");
  const ready = () => {
    setZoom(1);
    centerOnCluster();
    handleDeepLink();
  };
  img.complete ? ready() : img.addEventListener("load", ready, { once: true });
}

main();
