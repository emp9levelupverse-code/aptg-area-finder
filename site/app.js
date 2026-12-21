// AP-TG Area Finder: static client. Loads data/areas.json (PIN areas) and data/places.json
// (districts, mandals, cities, wards, villages), then filters and sorts in memory.
"use strict";

const PAGE = 200;
const $ = (id) => document.getElementById(id);
const nf = new Intl.NumberFormat("en-IN");

// Common spellings / old and new names, so "Ongolu" finds Ongole and "Rajahmundry" finds Rajamahendravaram.
const ALIASES = [
  ["ongole", "ongolu"],
  ["prakasam", "prakasham"],
  ["rajahmundry", "rajamahendravaram", "rajamundry", "rajahmahendravaram", "rajamahendri"],
  ["visakhapatnam", "vishakhapatnam", "vizag", "visakhapatanam"],
  ["vijayawada", "bezawada"],
  ["kadapa", "cuddapah"],
  ["anantapur", "anantapuramu", "ananthapur", "ananthapuramu", "anantapuram"],
  ["chittoor", "chitoor", "chittur"],
  ["kurnool", "karnool"],
  ["vizianagaram", "vizianagram", "vijayanagaram"],
  ["srikakulam", "sikkolu"],
  ["nellore", "nelluru"],
  ["guntur", "gunturu"],
  ["tirupati", "tirupathi"],
  ["amalapuram", "amlapuram"],
  ["warangal", "orugallu"],
  ["hanamkonda", "hanumakonda"],
  ["nalgonda", "nalagonda"],
  ["karimnagar", "karimnagr"],
  ["khammam", "kammam"],
  ["secunderabad", "secundrabad"],
  ["kukatpally", "kukatpalli", "kphb", "k p h b", "kukatpally housing board"],
  ["ameerpet", "amirpet", "ameerpeth"],
  ["hitec", "hitech", "hi tech", "hitex", "cyberabad"],   // HITEC City post office = Cyberabad S.O (500081)
  ["madhapur", "cyberabad"],
  ["sr nagar", "s r nagar", "srnagar", "sanjeev reddy nagar", "sanjeeva reddy nagar", "sanjeevareddy nagar"],
  ["lb nagar", "l b nagar", "lal bahadur nagar", "lal bahadurnagar"],
  ["as rao nagar", "a s rao nagar", "dr as rao nagar"],
  ["ecil", "e c i l"],
  ["dilsukhnagar", "dilsukh nagar"],
  ["erragadda", "eragadda"],
  ["ranga reddy", "rangareddy", "rangareddi"],
  ["mahabubnagar", "mahbubnagar"],
];
const ALIAS_OF = new Map();
// A word may sit in several groups (e.g. "cyberabad"): it then matches the union of them.
for (const group of ALIASES) for (const w of group) ALIAS_OF.set(w, [...new Set([...(ALIAS_OF.get(w) || []), ...group])]);

// ---------------------------------------------------------------- tabs
const NUM = "num";
const TABS = {
  areas: {
    label: "Areas & PIN codes", unit: ["area", "areas"],
    cols: () => $("group").checked
      ? [["state", "State"], ["district", "District"], ["city", "Main city"], ["pin", "PIN code", "pin"],
         ["names", "Areas in this PIN", "names"], ["pop", "People*", NUM], ["dens", "People per km²*", NUM]]
      : [["state", "State"], ["district", "District"], ["city", "Main city"], ["office", "Area"],
         ["pin", "PIN code", "pin"], ["pop", "People*", NUM], ["dens", "People per km²*", NUM],
         ["names", "All areas in this PIN", "names", "nosort"]],
    csv: () => $("group").checked
      ? [["State", "state"], ["District", "district"], ["Main city", "city"], ["PIN code", "pin"],
         ["Areas in PIN", "names"], ["People (estimated now, whole PIN)", "pop"], ["People per km2", "dens"]]
      : [["State", "state"], ["District", "district"], ["Main city", "city"], ["Area", "office"],
         ["Office type", "type"], ["PIN code", "pin"], ["People (estimated now, whole PIN)", "pop"],
         ["People per km2", "dens"], ["All areas in PIN", "names"]],
    note: "Every post-office area. All areas that share a PIN code show that PIN code's total people.",
  },
  cities: {
    label: "Cities & towns", unit: ["city / town", "cities / towns"],
    cols: () => [["state", "State"], ["district", "District"], ["city", "City / town"], ["wards", "Wards", NUM],
                 ["people", "People*", NUM]],
    csv: () => [["State", "state"], ["District", "district"], ["City / town", "city"], ["Wards", "wards"],
                ["People (estimated now)", "people"]],
    note: "Municipal corporations, municipalities and nagar panchayats, with everyone living inside the city limits.",
  },
  wards: {
    label: "City wards", unit: ["ward", "wards"],
    cols: () => [["state", "State"], ["district", "District"], ["city", "City / town"], ["ward_no", "Ward no.", NUM],
                 ["ward", "Ward / area"], ["people", "People*", NUM]],
    csv: () => [["State", "state"], ["District", "district"], ["City / town", "city"], ["Ward no.", "ward_no"],
                ["Ward / area", "ward"], ["People (estimated now)", "people"]],
    note: "Wards of each city and town with the people living in each. Some cities publish wards by number only.",
  },
  villages: {
    label: "Villages", unit: ["village", "villages"],
    cols: () => [["state", "State"], ["district", "District"], ["mandal", "Mandal"], ["village", "Village"],
                 ["census2011", "People (Census 2011)", NUM], ["people", "People now*", NUM]],
    csv: () => [["State", "state"], ["District", "district"], ["Mandal", "mandal"], ["Village", "village"],
                ["People (Census 2011, Government of India)", "census2011"], ["People (estimated now)", "people"]],
    note: "Every census village, with the official Census of India count and today's estimate.",
  },
  mandals: {
    label: "Mandals", unit: ["mandal", "mandals"],
    cols: () => [["state", "State"], ["district", "District"], ["mandal", "Mandal"],
                 ["census2011", "People (Census 2011)", NUM], ["people", "People now*", NUM]],
    csv: () => [["State", "state"], ["District", "district"], ["Mandal", "mandal"],
                ["People (Census 2011, Government of India)", "census2011"], ["People (estimated now)", "people"]],
    note: "Every mandal (its towns and villages together), with the official Census of India count and today's estimate.",
  },
  districts: {
    label: "Districts", unit: ["district", "districts"],
    cols: () => [["state", "State"], ["district", "District"], ["census2011", "People (Census 2011)", NUM],
                 ["people", "People now*", NUM]],
    csv: () => [["State", "state"], ["District", "district"],
                ["People (Census 2011, Government of India)", "census2011"], ["People (estimated now)", "people"]],
    note: "Districts as counted in the last government census. Newer districts were later carved out of these.",
  },
};

const state = { tab: "areas", data: {}, view: [], shown: 0, sort: {}, meta: {} };
for (const k in TABS) state.sort[k] = { key: k === "areas" ? "pop" : "people", dir: -1 };

// ---------------------------------------------------------------- load
function norm(s) {
  return String(s ?? "").toLowerCase().normalize("NFKD").replace(/[^a-z0-9 ]+/g, " ").replace(/\s+/g, " ").trim();
}

async function getJson(url) {
  const res = await fetch(url, { cache: "no-cache" });
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return res.json();
}

function loadAreas(doc) {
  const L = doc.lookup, rows = [], pins = new Map();
  for (const [s, d, c, office, pin, t] of doc.rows) {
    const p = doc.pins[pin] || {};
    const r = { state: L.state[s], district: L.district[d], city: L.city[c], office, pin, type: L.office_type[t],
                pop: p.pop ?? null, dens: p.dens ?? null };
    r.hay = norm(`${r.state} ${r.district} ${r.city} ${r.office}`);
    rows.push(r);
    let g = pins.get(pin);
    if (!g) pins.set(pin, (g = { pin, state: r.state, pop: r.pop, dens: r.dens, offices: [], districts: new Set(), cities: new Set() }));
    g.offices.push(office);
    g.districts.add(r.district);
    if (r.city) g.cities.add(r.city);
  }
  for (const g of pins.values()) {
    g.offices.sort((a, b) => a.localeCompare(b));
    g.names = g.offices.join(", ");
    g.district = [...g.districts].join(" / ");
    g.city = [...g.cities].join(" / ");
  }
  for (const r of rows) r.names = pins.get(r.pin).names;
  state.data.areas = rows;
  state.pins = pins;
  state.meta.areas = doc.meta || {};
}

function loadPlaces(doc) {
  const mk = (arr, keys, hayKeys) => arr.map((a) => {
    const r = {};
    keys.forEach((k, i) => (r[k] = a[i]));
    r.hay = norm(hayKeys.map((k) => r[k]).join(" "));
    return r;
  });
  state.data.cities = mk(doc.cities, ["state", "district", "city", "wards", "people"], ["state", "district", "city"]);
  state.data.wards = mk(doc.wards, ["state", "district", "city", "ward_no", "ward", "people"], ["state", "district", "city", "ward"]);
  state.data.villages = mk(doc.villages, ["state", "district", "mandal", "village", "census2011", "people"], ["state", "district", "mandal", "village"]);
  state.data.mandals = mk(doc.mandals, ["state", "district", "mandal", "census2011", "people"], ["state", "district", "mandal"]);
  state.data.districts = mk(doc.districts, ["state", "district", "census2011", "people"], ["state", "district"]);
  state.meta.places = doc.meta || {};
}

// ---------------------------------------------------------------- search
function matches(row, tokens) {
  for (const t of tokens) {
    if (/^\d+$/.test(t)) {
      if (!row.pin || !row.pin.startsWith(t)) return false;
      continue;
    }
    const alts = ALIAS_OF.get(t) || [t];
    if (!alts.some((a) => row.hay.includes(a))) return false;
  }
  return true;
}

function tokensOf(q) {
  let s = ` ${norm(q)} `;
  // Keep known multi-word names ("hi tech", "k p h b", "ranga reddy") together.
  for (const w of ALIAS_OF.keys()) if (w.includes(" ") && s.includes(` ${w} `)) s = s.replace(` ${w} `, ` ${w.replace(/ /g, "_")} `);
  return s.trim().split(" ").filter(Boolean)
    .map((t) => t.replace(/_/g, " "))
    .filter((t) => !["district", "dist", "city", "town", "area", "areas", "mandal"].includes(t));
}

function compute() {
  const tab = state.tab;
  const tokens = tokensOf($("q").value);
  let rows = (state.data[tab] || []).filter((r) => matches(r, tokens));
  if (tab === "areas" && $("group").checked) {
    const seen = new Set();
    rows = rows.filter((r) => !seen.has(r.pin) && seen.add(r.pin)).map((r) => state.pins.get(r.pin));
  }
  const { key, dir } = state.sort[tab];
  rows.sort((a, b) => {
    const x = a[key], y = b[key];
    if (x == null && y == null) return 0;
    if (x == null) return 1;           // blanks always last
    if (y == null) return -1;
    const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return c * dir;
  });
  state.view = rows;
  state.shown = 0;
  writeHash();
  render();
}

// ---------------------------------------------------------------- render
function renderTabs() {
  const nav = $("tabs");
  nav.replaceChildren();
  for (const [k, t] of Object.entries(TABS)) {
    const n = state.data[k]?.length;
    if (!n) continue;
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "tab");
    b.className = "tab";
    b.setAttribute("aria-selected", String(k === state.tab));
    b.textContent = t.label;
    const c = document.createElement("span");
    c.className = "count";
    c.textContent = nf.format(n);
    b.appendChild(c);
    b.addEventListener("click", () => { state.tab = k; compute(); });
    nav.appendChild(b);
  }
  $("areaControls").hidden = state.tab !== "areas";
  $("tabNote").textContent = TABS[state.tab].note;
}

function renderHead() {
  const tr = $("head");
  tr.replaceChildren();
  const s = state.sort[state.tab];
  const copyColKeys = COPY_COL_KEYS[state.tab] || COPY_COL_KEYS_DEFAULT;
  for (const [key, label, opt, nosort] of TABS[state.tab].cols()) {
    const th = document.createElement("th");
    th.scope = "col";
    if (opt === NUM) th.className = "num";
    const inner = document.createElement("span");
    inner.className = "th-inner";
    if (nosort) {
      inner.textContent = label;
    } else {
      th.setAttribute("aria-sort", s.key === key ? (s.dir > 0 ? "ascending" : "descending") : "none");
      const b = document.createElement("button");
      b.type = "button";
      b.className = "sort-btn";
      b.textContent = label;
      b.addEventListener("click", () => {
        if (s.key === key) s.dir *= -1;
        else { s.key = key; s.dir = opt === NUM ? -1 : 1; }
        compute();
      });
      inner.appendChild(b);
    }
    if (copyColKeys.has(key) && state.view.length > 0) {
      inner.appendChild(copyColumnButton(key, label));
    }
    th.appendChild(inner);
    tr.appendChild(th);
  }
}

function updateToolbarCopyButtons() {
  const n = state.view.length;
  const isAreas = state.tab === "areas";
  const grouped = isAreas && $("group").checked;
  const copyAreasBtn = $("copyAreas");
  const copyPinsBtn = $("copyPins");

  copyAreasBtn.hidden = !isAreas;
  copyPinsBtn.hidden = !isAreas;
  if (!isAreas) return;

  copyAreasBtn.disabled = n === 0;
  copyPinsBtn.disabled = n === 0;
  for (const btn of [copyAreasBtn, copyPinsBtn]) {
    clearTimeout(btn._resetTimer);
    delete btn.dataset.origText;
    btn.classList.remove("done");
  }
  copyAreasBtn.textContent = n ? `Copy all Areas (${nf.format(n)})` : "Copy all Areas";
  copyAreasBtn.title = grouped
    ? `Copy all ${nf.format(n)} PIN area lists (one row per line, matches current sort & filter)`
    : `Copy all ${nf.format(n)} area names from the Area column (one per line, matches current sort & filter)`;
  copyPinsBtn.textContent = n ? `Copy all PIN codes (${nf.format(n)})` : "Copy all PIN codes";
  copyPinsBtn.title = `Copy all ${nf.format(n)} PIN codes (one per line, matches current sort & filter)`;
}

function render() {
  renderTabs();
  renderHead();
  $("body").replaceChildren();
  appendPage();
  const n = state.view.length;
  const unit = state.tab === "areas" && $("group").checked ? ["PIN code", "PIN codes"] : TABS[state.tab].unit;
  const q = $("q").value.trim();
  $("status").textContent = n
    ? `${nf.format(n)} ${n === 1 ? unit[0] : unit[1]}${q ? ` matching “${q}”` : ""}.`
    : q ? `No ${unit[1]} match “${q}”. Try another tab, a district, a city or the first digits of a PIN code.` : "";
  $("results").hidden = n === 0;
  $("csv").disabled = n === 0;
  $("csv").textContent = n ? `Download CSV (${nf.format(n)} row${n === 1 ? "" : "s"})` : "Download CSV";
  updateToolbarCopyButtons();
}

function appendPage() {
  const body = $("body");
  const cs = TABS[state.tab].cols();
  const frag = document.createDocumentFragment();
  const end = Math.min(state.view.length, state.shown + PAGE);
  for (let i = state.shown; i < end; i++) {
    const r = state.view[i];
    const tr = document.createElement("tr");
    for (const [key, label, opt] of cs) {
      const td = document.createElement("td");
      td.dataset.label = label.replace("*", "");
      if (opt) td.className = opt;
      const v = r[key];
      const text = v == null || v === "" ? "—" : opt === NUM ? nf.format(v) : String(v);
      if (COPYABLE.has(key) && v != null && v !== "") {
        const wrap = document.createElement("span");
        wrap.className = "val";
        wrap.append(text, copyButton(String(v), label));
        td.appendChild(wrap);
      } else {
        td.textContent = text;
      }
      if (key === "office" && r.type) {
        const tag = document.createElement("span");
        tag.className = "tag";
        tag.textContent = r.type;
        tag.title = { BO: "Branch office", SO: "Sub office", HO: "Head office", PO: "Post office" }[r.type] || r.type;
        (td.querySelector(".val") || td).appendChild(tag);
      }
      tr.appendChild(td);
    }
    frag.appendChild(tr);
  }
  body.appendChild(frag);
  state.shown = end;
  const left = state.view.length - end;
  $("more").hidden = left <= 0;
  $("more").textContent = `Show ${nf.format(Math.min(PAGE, left))} more (${nf.format(left)} left)`;
}

// ---------------------------------------------------------------- copy buttons
const COPYABLE = new Set(["office", "pin", "names", "city", "ward", "village", "mandal"]);
const COPY_COL_KEYS_DEFAULT = new Set();
const COPY_COL_KEYS = {
  areas: new Set(["office", "pin", "names"]),
};

let toastTimer;
function showToast(msg, isError = false) {
  const el = $("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 2200);
}

async function copyText(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fall through to execCommand fallback.
  }
  try {
    const ta = Object.assign(document.createElement("textarea"), { value: text });
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  } catch {
    return false;
  }
}

async function copyColumn(key, label, triggerBtn) {
  if (!state.view.length) return;
  const text = state.view.map((r) => (r[key] == null ? "" : String(r[key]))).join("\n");
  const ok = await copyText(text);
  const cleanLabel = label.replace("*", "");
  if (ok) {
    if (triggerBtn) {
      const orig = triggerBtn.dataset.origText || triggerBtn.textContent;
      triggerBtn.dataset.origText = orig;
      triggerBtn.textContent = triggerBtn.classList.contains("copy-col") ? "✓ Copied" : `✓ Copied ${nf.format(state.view.length)}`;
      triggerBtn.classList.add("done");
      clearTimeout(triggerBtn._resetTimer);
      triggerBtn._resetTimer = setTimeout(() => {
        triggerBtn.textContent = orig;
        triggerBtn.classList.remove("done");
      }, 1500);
    }
    showToast(`Copied ${nf.format(state.view.length)} ${cleanLabel} row${state.view.length === 1 ? "" : "s"} (one per line)`);
  } else {
    showToast(`Could not copy ${cleanLabel}. Please try Download CSV.`, true);
  }
}

function copyColumnButton(key, label) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "copy-col";
  b.textContent = "Copy all";
  const cleanLabel = label.replace("*", "");
  b.title = `Copy all ${nf.format(state.view.length)} values in the "${cleanLabel}" column (one per line, matches current sort & filter)`;
  b.setAttribute("aria-label", b.title);
  b.addEventListener("click", (e) => {
    e.stopPropagation();
    copyColumn(key, label, b);
  });
  return b;
}

function copyButton(text, label) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "copy";
  b.textContent = "⧉";
  b.title = `Copy ${label.replace("*", "").replace(/^[A-Z][a-z]/, (m) => m.toLowerCase())}: ${text}`;
  b.setAttribute("aria-label", b.title);
  b.addEventListener("click", async (e) => {
    e.stopPropagation();
    const ok = await copyText(text);
    if (!ok) {
      showToast("Copy failed in this browser.", true);
      return;
    }
    b.textContent = "✓";
    b.classList.add("done");
    setTimeout(() => { b.textContent = "⧉"; b.classList.remove("done"); }, 1200);
  });
  return b;
}

// ---------------------------------------------------------------- CSV
function csvCell(v) {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;           // no spreadsheet formula injection
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

function downloadCsv() {
  const spec = TABS[state.tab].csv();
  const lines = [spec.map(([h]) => csvCell(h)).join(",")];
  for (const r of state.view) lines.push(spec.map(([, k]) => csvCell(r[k])).join(","));
  const blob = new Blob(["\uFEFF" + lines.join("\r\n") + "\r\n"], { type: "text/csv;charset=utf-8" });
  const slug = norm($("q").value).replace(/ /g, "-").slice(0, 40) || "all";
  const grouped = state.tab === "areas" && $("group").checked;
  const a = Object.assign(document.createElement("a"), {
    href: URL.createObjectURL(blob),
    download: `ap-tg-${state.tab}-${slug}${grouped ? "-by-pin" : ""}.csv`,
  });
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
}

// ---------------------------------------------------------------- URL hash (shareable searches)
function writeHash() {
  const p = new URLSearchParams();
  if (state.tab !== "areas") p.set("tab", state.tab);
  if ($("q").value.trim()) p.set("q", $("q").value.trim());
  if ($("group").checked) p.set("by", "pin");
  const h = p.toString();
  history.replaceState(null, "", h ? `#${h}` : location.pathname + location.search);
}
function readHash() {
  const p = new URLSearchParams(location.hash.slice(1));
  $("q").value = p.get("q") || "";
  $("group").checked = p.get("by") === "pin";
  if (TABS[p.get("tab")] && state.data[p.get("tab")]) state.tab = p.get("tab");
}

// ---------------------------------------------------------------- wire up
let timer;
$("searchForm").addEventListener("submit", (e) => { e.preventDefault(); clearTimeout(timer); compute(); });
$("q").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(compute, 150); });
$("group").addEventListener("change", compute);
$("more").addEventListener("click", appendPage);
$("csv").addEventListener("click", downloadCsv);
$("copyAreas").addEventListener("click", () => {
  const grouped = state.tab === "areas" && $("group").checked;
  copyColumn(grouped ? "names" : "office", grouped ? "Areas in this PIN" : "Area", $("copyAreas"));
});
$("copyPins").addEventListener("click", () => copyColumn("pin", "PIN code", $("copyPins")));

Promise.all([
  getJson("data/areas.json").then(loadAreas),
  getJson("data/places.json").then(loadPlaces).catch(() => {}),
])
  .then(() => {
    const m = state.meta.areas || {}, pm = state.meta.places || {};
    $("bnd-src").textContent = m.boundary_source || "India Post";
    $("meta-line").textContent = `Data updated ${pm.generated || m.generated || "?"}.`;
    fetch("data/ap-tg-all-areas.csv", { method: "HEAD" }).then((r) => { if (r.ok) $("fulllist").hidden = false; }).catch(() => {});
    readHash();
    compute();
  })
  .catch((e) => {
    $("status").innerHTML = '<span class="warn"></span>';
    $("status").firstChild.textContent = `Could not load the data (${e.message}).`;
  });
