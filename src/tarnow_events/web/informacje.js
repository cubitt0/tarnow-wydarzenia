// Informacje. On the calendar: the section of tiles under it, each a link to a page of its own, and the section's chip
// (loaded after the calendar is drawn, kalendarz.html: window.INFO; nothing here holds up the first paint).
// On those pages (INFO.lib: /informacje/…, /co-tu-powstaje/) it is a library of widgets: window.InfoWidgets.
(() => {
const INFO = window.INFO || {};
const TODAY = new Date(todayKey() + "T12:00:00");
let DATA = {utrudnienia: 0, syreny: null, budzety: []};

const KIND = {
  closed: {ic: "block", lab: "Zamknięta", line: "closed"},
  oneway: {ic: "arrow_right_alt", lab: "Jeden kierunek", line: "restr"},
  narrow: {ic: "compress", lab: "Zwężenie / jedna jezdnia", line: "restr"},
  turn: {ic: "do_not_disturb_on", lab: "Zakaz skrętu", line: "restr"},
  detour: {ic: "alt_route", lab: "Objazd", line: "detour"},
  ban: {ic: "local_shipping", lab: "Ograniczenie tonażu", line: "restr"},
  walk: {ic: "directions_walk", lab: "Piesi i rowery", line: "restr"},
  taxi: {ic: "local_taxi", lab: "Taksówki"},
  info: {ic: "info", lab: "Informacja"},
  good: {ic: "check_circle", lab: "Już gotowe", line: "good"},
  bus: {ic: "directions_bus", lab: "Autobusy"},
};
const LINE = {closed: {c: "#d23b2f", lab: "zamknięte"}, restr: {c: "#ef8f00", lab: "utrudnienia"}, detour: {c: "#3b5bdb", lab: "objazd", dash: 1},
              good: {c: "#2f9e57", lab: "już gotowe", thin: 1}};
const TL = {oficjalne: {ic: "verified"}, zmiana: {ic: "fork_right"}, opoznienie: {ic: "hourglass_bottom"}, zapowiedz: {ic: "event_upcoming"},
            komunikacja: {ic: "directions_bus"}, postep: {ic: "construction"}, ogolne: {ic: "newspaper"}};
const MS = {plan: {ic: "edit_note"}, umowa: {ic: "handshake"}, start: {ic: "construction"}, zmiana: {ic: "fork_right"}, opoznienie: {ic: "hourglass_bottom"},
            koniec_plan: {ic: "sports_score"}, koniec: {ic: "flag"}};
const MON = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];
const MONN = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień"];
const H = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const D = s => new Date(s + "T12:00:00");
const isDate = s => /^\d{4}-\d\d-\d\d$/.test(s || "");
const fd = (s, y) => { if (!isDate(s)) return s || "?"; const d = D(s); return `${d.getDate()} ${MON[d.getMonth()]}${y || d.getFullYear() !== TODAY.getFullYear() ? " " + d.getFullYear() : ""}`; };
const longDate = s => { const d = D(s); return `${d.getDate()} ${MONTHS_GEN[d.getMonth()]} ${d.getFullYear()}`; };
const months = (a, b) => Math.max(1, Math.round((b - a) / (30.44 * 864e5)));
const urlOf = it => "informacje/" + it.slug + "/";
const isOn = () => !state.off.has("informacje");
const artykuly = n => n + " " + (n === 1 ? "artykuł" : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "artykuły" : "artykułów");
const host = u => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return ""; } };

function statusTxt(it) {
  // nothing new about it for a month (the build's rule): off the lists, its page says since when
  if (it.quiet && it.status !== "zakonczone") return ["quiet", "Brak wieści od " + fd(it.quiet)];
  if (it.status === "konczy") return ["konczy", "Kończy się"];
  if (it.status === "zakonczone") return ["done", "Zakończone"];
  if (it.status === "planowane") return ["plan", "Wkrótce"];
  return ["trwa", "Trwa"];
}
// ---------- map drawing ----------
// the changes' lines; a work with none (nothing said of its traffic) has its own street in `line`
const drawnOf = it => it.line ? [...(it.changes || []), {lines: [it.line]}] : it.changes || [];
function featsOf(items) {
  const F = [], mk = [];
  for (const it of items) {
    for (const c of drawnOf(it)) for (const ln of c.lines || []) {
      const L = LINE[KIND[c.k]?.line] || LINE.restr;
      F.push({type: "Feature", properties: {id: it.id, c: L.c, dash: L.dash ? 1 : 0, thin: L.thin ? 1 : 0}, geometry: {type: "LineString", coordinates: ln}});
    }
    if (it.marker?.at) mk.push({at: it.marker.at, it});
  }
  return {F, mk};
}
function bboxOf(items) {
  const {F, mk} = featsOf(items); let a = [99, 99, -99, -99];
  const add = ([x, y]) => { a = [Math.min(a[0], x), Math.min(a[1], y), Math.max(a[2], x), Math.max(a[3], y)]; };
  F.forEach(f => f.geometry.coordinates.forEach(add)); mk.forEach(m => add(m.at));
  if (a[0] === 99) return null;
  const pad = .0012;  // a lone point still shows its streets
  return [[a[0] - pad, a[1] - pad], [a[2] + pad, a[3] + pad]];
}
function addLines(m, items, pre, before) {  // before: the layer they go under
  const {F} = featsOf(items), data = {type: "FeatureCollection", features: F};
  if (m.getSource(pre)) return m.getSource(pre).setData(data);
  m.addSource(pre, {type: "geojson", data});
  const z = (a, b) => ["interpolate", ["linear"], ["zoom"], 11, a, 17, b];
  m.addLayer({id: `${pre}-good`, type: "line", source: pre, filter: ["==", ["get", "thin"], 1], layout: {"line-cap": "round"}, paint: {"line-color": ["get", "c"], "line-width": z(2, 6)}}, before);
  m.addLayer({id: `${pre}-case`, type: "line", source: pre, filter: ["==", ["get", "thin"], 0], layout: {"line-cap": "round", "line-join": "round"},
    paint: {"line-color": "#fff", "line-width": z(5, 16), "line-opacity": .9}}, before);
  m.addLayer({id: `${pre}-line`, type: "line", source: pre, filter: ["all", ["==", ["get", "dash"], 0], ["==", ["get", "thin"], 0]], layout: {"line-cap": "round", "line-join": "round"},
    paint: {"line-color": ["get", "c"], "line-width": z(3, 11)}}, before);
  m.addLayer({id: `${pre}-dash`, type: "line", source: pre, filter: ["==", ["get", "dash"], 1], layout: {"line-join": "round"},
    paint: {"line-color": ["get", "c"], "line-width": z(2.5, 8), "line-dasharray": [1.2, 1]}}, before);
}
// ---------- the chip (kalendarz.html draws it from the first paint) and the section ----------
function chip(n) {
  const b = document.querySelector('#cats [data-c="informacje"]');
  if (!b) return;
  b.setAttribute("aria-pressed", String(isOn()));
  b.querySelector(".n").textContent = n;
  b.classList.toggle("zero", !n);
  paintLine();  // its twin under the date on wide screens (kalendarz.html)
}
// How much there is behind the tiles: a tile of a list counts what is on it (n), the others are one each. As count() in site.py.
const total = all => all.reduce((sum, x) => sum + (x.n ?? 1), 0);
window.infoRefresh = () => {
  const box = document.getElementById("utr"), all = tiles();
  chip(total(all));
  if (!box) return;
  box.hidden = !isOn();
  const key = isOn() ? all.map(i => i.img + i.st).join() + todayKey() + (isDark() ? "d" : "l") : "";
  if (box.dataset.key === key) return;
  box.dataset.key = key;
  box.innerHTML = key && `<div class="sec"><span class="ms">info</span>Informacje<span class="cnt">${total(all)}</span><span class="line"></span></div><div class="ugrid ustand">${all.map(tile).join("")}</div>`;
};

// ---------- the detail ----------
const CONE = (w = 64) => `<svg class="cone" width="${w}" viewBox="0 0 64 80" aria-hidden="true"><path d="M6 78h52l-7-9H13z" fill="#3b3f45"/>
  <path d="M15 69 28 6h8l13 63z" fill="#f36f21"/><path d="M20 46h24l-2.4-11H22.4zM24.6 24h14.8l-1.7-8H26.3z" fill="#fff"/>
  <path d="M28 6h4l-9 63h-6z" fill="#ff9a52" opacity=".5"/></svg>`;
// Google Street View at a point ([lon, lat]): the nearest photo, turned to it; no key needed
const streetView = (at, cls) => `<a class="${cls}" href="https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${at[1]},${at[0]}" target="_blank" rel="noopener"><svg class="svi" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="4.6" r="3.1"/><path d="M8 9.6c0-1 .8-1.7 1.7-1.7h4.6c.9 0 1.7.7 1.7 1.7v4.3h-1.6v4.3H9.6v-4.3H8z"/><path d="M6.6 16.3C3.9 16.9 2.4 18 2.4 19.2c0 1.9 4.3 3.3 9.6 3.3s9.6-1.4 9.6-3.3c0-1.2-1.5-2.3-4.2-2.9" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>Street View</a>`;
const posterHead = it => `<header class="pst ha"><span class="ha-cone">${CONE(70)}</span><div class="ptx"><span class="pk">Utrudnienie w ruchu${it.media ? " · według doniesień mediów" : ""}</span>
  <h2>${H(it.title)}</h2><p class="pp">${H(it.place)}${it.town && it.town !== "Tarnów" ? " · " + H(it.town) : ""}</p>${it.marker?.at && !it.marker.approx ? streetView(it.marker.at, "pst-sv") : ""}</div></header>`;
const W = {};
const sec = (ic, t, n) => `<div class="whd"><span class="ms">${ic}</span><span>${t}</span>${n ? `<span class="cnt">${n}</span>` : ""}</div>`;
// "od początek 2025" → "od początku 2025": a rough start date after "od" takes the genitive.
const odText = s => (s || "").replace(/^początek /, "początku ").replace(/^koniec /, "końca ").replace(/^połowa /, "połowy ");
function progressTxt(it) {
  if (!isDate(it.from)) return "";
  if (!isDate(it.to)) return `trwa ${months(D(it.from), TODAY)} mies.`;
  const left = Math.round((D(it.to) - TODAY) / 864e5);
  return left < 0 ? `planowany termin minął ${-left} ${-left === 1 ? "dzień" : "dni"} temu` : left < 45 ? `${left} dni do planowanego końca` : `zostało ok. ${months(TODAY, D(it.to))} mies.`;
}
// Termin, built like an event's "Kiedy" box (.wbox): date tiles, one big line, one small line, the status where events say "za 8 dni".
W.termin = it => {
  const [st, sl] = statusTxt(it);
  const tile = s => { if (!isDate(s)) return `<div class="wtile q"><span>koniec</span><b>?</b><span>&nbsp;</span></div>`; const d = D(s);
    return `<div class="wtile"><span>${MON[d.getMonth()]}</span><b>${d.getDate()}</b><span>${d.getFullYear()}</span></div>`; };
  const fromKnown = isDate(it.from) && !(it.from_text && it.from.endsWith("-01"));
  const from = fromKnown ? "od " + longDate(it.from) : it.from_text ? "od " + odText(it.from_text) : "";
  const big = isDate(it.to) ? (it.status === "konczy" ? "plan: " + longDate(it.to) : "do " + longDate(it.to)) : from || "termin nieznany";
  const endTxt = isDate(it.to) ? "" : !it.to_text || /nieznany|nie podano/.test(it.to_text) ? "końca nie podano" : "koniec: " + it.to_text;
  const small = [isDate(it.to) ? from : endTxt, progressTxt(it)].filter(Boolean).join(" · ");
  const startTile = isDate(it.from) && fromKnown ? tile(it.from)
    : `<div class="wtile q"><span>start</span><b>?</b><span>${H((it.from_text || "").split(" ").pop() || "")}</span></div>`;
  return `<section class="wbox wterm" style="${catVars("informacje")}"><div class="wtiles">${startTile}<span class="ms warr">arrow_forward</span>${tile(it.to)}</div>
    <div class="wtx"><span class="plab">Termin</span><div class="wtime">${H(big)}</div><div class="wdate">${H(small)}</div></div>
    <span class="wrel st-${st}">${sl}</span></section>`;
};
// Each change wears the Polish road sign it stands for: bans round with a red ring, orders and information blue squares,
// warnings yellow triangles, temporary detours yellow boards.
const RING = inner => `<circle cx="20" cy="20" r="16" fill="#fff" stroke="#d32f2f" stroke-width="5"/>${inner}`;
const SQ = (inner, c = "#1f5fbf") => `<rect x="3" y="3" width="34" height="34" rx="5" fill="${c}"/>${inner}`;
const SIGNS = {
  closed: RING(""),
  turn: RING(`<path d="M24 29V19h-7" stroke="#111" stroke-width="3" fill="none"/><path d="M17 14l-6 5 6 5z" fill="#111"/><path d="M11 30 29 10" stroke="#d32f2f" stroke-width="3.5"/>`),
  ban: RING(`<text x="20" y="24.5" text-anchor="middle" font-family="Arial,sans-serif" font-size="12" font-weight="800" fill="#111">16t</text>`),
  narrow: `<path d="M20 4 37 34H3z" fill="#ffd23f" stroke="#d32f2f" stroke-width="3.5" stroke-linejoin="round"/><path d="M15.5 31v-5l3.2-4V14M24.5 31v-5l-3.2-4V14" stroke="#111" stroke-width="2.2" fill="none"/>`,
  oneway: SQ(`<path d="M20 31V13" stroke="#fff" stroke-width="4"/><path d="M12.5 16 20 7.5l7.5 8.5z" fill="#fff"/>`),
  detour: `<rect x="2" y="8" width="36" height="24" rx="3" fill="#ffd23f" stroke="#111" stroke-width="2"/><path d="M10 27v-7h13" stroke="#111" stroke-width="3" fill="none"/><path d="M23 14.5 30 20l-7 5.5z" fill="#111"/>`,
  good: SQ(`<path d="M11 20.5l6 6 12-12.5" stroke="#fff" stroke-width="4" fill="none" stroke-linecap="round"/>`, "#2f9e57"),
  info: SQ(`<text x="20" y="28" text-anchor="middle" font-family="Arial,sans-serif" font-size="20" font-weight="800" fill="#fff">i</text>`),
  taxi: SQ(`<text x="20" y="24" text-anchor="middle" font-family="Arial,sans-serif" font-size="10" font-weight="800" fill="#fff">TAXI</text>`),
};
const PICTO = {local_hospital: `<rect x="2" y="2" width="36" height="36" rx="4" fill="#1f5fbf"/><rect x="8" y="8" width="24" height="24" rx="2" fill="#fff"/><path d="M17 11h6v6h6v6h-6v6h-6v-6h-6v-6h6z" fill="#d32f2f"/>`,
  directions_walk: `<rect x="2" y="2" width="36" height="36" rx="4" fill="#1f5fbf"/><circle cx="17" cy="9.5" r="3" fill="#fff"/><path d="M15.5 14l-4 4.5 1.6 1.4 2.9-3 .6 5.4-3.8 8.7 2.3 1 3.6-7.8 3 3.6.6 4.2h2.4l-.9-5.4-3.4-4.3-.6-4.7 1.9 1.8 3.8 1 .5-2.2-3.2-.9-3.5-3.6c-.6-.6-1.4-.8-2.2-.7z" fill="#fff"/>`};
const sign = k => SIGNS[k] ? `<svg class="rs" viewBox="0 0 40 40" aria-hidden="true">${SIGNS[k]}</svg>`
  : `<span class="rs rsq"><span class="ms">${KIND[k]?.ic || "info"}</span></span>`;
// Co się zmieniło: every change in one place, all as the same tiles: the changes (the detour too), the way to a key place, what comes next.
W.zmiany = it => {
  // a change that came after the start says since when ("od 2 gru"): else it reads as there from the first day
  const tile = (icon, a, b, tip, lead, since) => `<div class="ch${lead ? " lead" : ""}"><span class="chs" data-tip="${H(tip)}">${icon}</span><p>${since ? `<i class="chd">od ${H(fd(since))}</i>` : ""}<b>${H(a)}</b>${b ? `<span>${H(b)}</span>` : ""}</p></div>`;
  const later = c => isDate(c.since) && (!isDate(it.from) || c.since > it.from) ? c.since : "";
  const tiles = (it.changes || []).map((c, i) => tile(sign(c.k), c.w, c.d, KIND[c.k]?.lab || "", !i, later(c)));
  const acc = it.access;
  if (acc) tiles.push(tile(`<svg class="rs" viewBox="0 0 40 40" aria-hidden="true">${PICTO[acc.ic] || PICTO.directions_walk}</svg>`, acc.title, acc.t, "Dojazd"));
  if (it.next?.t) { const when = isDate(it.next.d) ? (d => `Od ${d.getDate()} ${MONTHS_GEN[d.getMonth()]}`)(D(it.next.d)) : "Wkrótce";
    tiles.push(tile(`<span class="rs rsq"><span class="ms">event_upcoming</span></span>`, `${when}: zmiana organizacji ruchu`, it.next.t, "Zapowiedź")); }
  if (!tiles.length) return "";
  return `<section class="wg wbx wchgw zm-b">${sec("fork_right", "Co się zmieniło")}<div class="wchg">${tiles.join("")}</div></section>`;
};
// Komunikacja miejska: the city's passenger display at a stop (black panel in a grey frame, the arms, a green clock;
// dot-matrix rows: line numbers green, stops blue, states red, replacements green, detours amber; one white info line).
const CREST = INFO.crest || "";
const clockNow = () => new Date().toTimeString().slice(0, 5);
setInterval(() => document.querySelectorAll("[data-clock]").forEach(c => { const t = clockNow(); if (c.textContent !== t) c.textContent = t; }), 5000);
W.komunikacja = it => { const b = it.bus; if (!b?.lines?.length) return "";
  const ST = {nieczynny: "#ff4a3d", "zastępczy": "#3ee86a", dodatkowy: "#3ee86a", objazd: "#ffb020"};
  const row = (first, name, st) => `<div class="sipr"><span class="sipf">${first}</span><span class="led sipst" style="--c:#59a8ff">${H(name)}</span><span class="led sips" style="--c:${ST[st] || "#ff4a3d"}">${H(st)}</span></div>`;
  const lines = l => `<span class="led" style="--c:#3ee86a">${l.map(H).join(" ")}</span>`;
  const said = [`Zmiany na liniach ${b.lines.join(", ")}`, ...(b.closed_stops || []).map(s => `${s}: nieczynny`),
                ...(b.rows || []).map(r => `${r.s}: ${r.st}`), b.info || ""].filter(Boolean).join(". ");
  return `<section class="wg bus-b" aria-label="Komunikacja miejska"><div class="sip" role="img" aria-label="${H(said)}">
    <div class="siph">${CREST}<b>Zmiany w komunikacji</b><span class="sipc led" style="--c:#3ee86a" data-clock>${clockNow()}</span></div>
    <div class="sipcol"><span>Linia</span><span>Stan</span></div>
    <div class="sipm"><div class="sipr"><span class="led sipn1" style="--c:#3ee86a">${b.lines.map(H).join(" ")}</span><span class="led sips" style="--c:#ff4a3d">zmiany</span></div>
      ${(b.closed_stops || []).map(c => row(`<span class="sipx">✕</span>`, c, "nieczynny")).join("")}
      ${(b.rows || []).map(r => row(r.l?.length ? lines(r.l) : `<span class="sipx">➜</span>`, r.s, r.st)).join("")}
      ${b.info ? `<div class="sipi"><span class="sipii">i</span><span class="led" style="--c:#f2f2f2">${H(b.info)}</span></div>` : ""}</div></div></section>`; };
// ---------- Oś czasu: the stages as stops on a striped route, "dziś" a red tick, the planned end a finish flag ----------
// A stage's date may be a day, a month ("2025-01") or a year; `by` is the day of the first text that tells of it, `was`
// says it is behind us. osKey: where it stands on the line; a planned end is at the end of its month or year.
const osKey = m => isDate(m.d) ? m.d : /^\d{4}(-\d\d)?$/.test(m.d || "") ? (m.t === "koniec_plan" || m.t === "koniec" && m.d.length === 4 ? (m.d + "-12").slice(0, 7) + "-31" : m.d) : m.by || "";
const osLab = m => m.by && !m.d ? "przed " + fd(m.by, true) : /^\d{4}-\d\d$/.test(m.d || "") ? `${MON[+m.d.slice(5) - 1]} ${m.d.slice(0, 4)}` : m.d ? fd(m.d, true) : "?";
function osStops(it) {
  const tk = todayKey(), stops = [], known = [], open = [], was = [];
  for (const m of it.milestones || []) { const k = osKey(m), year = /^\d{4}$/.test(m.d || "");
    (k && (!year || k <= tk) ? known : m.was ? was : open).push({...m, k}); }
  known.sort((a, b) => a.k < b.k ? -1 : a.k > b.k ? 1 : 0);
  for (const m of known) { if (!stops.some(s => s.now) && m.k > tk) stops.push({now: true, d: tk}); stops.push({...m, past: m.k <= tk}); }
  if (!stops.some(s => s.now)) stops.push({now: true, d: tk});
  // it is behind us, nobody knows since when: "?" before the next stage told after it, else right before today
  const all = it.milestones || [], end = m => /^koniec/.test(m.t), at = m => all.findIndex(x => x.t === m.t && x.n === m.n);
  for (const m of was) { const nx = end(m) ? -1 : stops.findIndex(s => s.now || s.k && !end(s) && at(s) > at(m));
    stops.splice(nx < 0 ? stops.findIndex(s => s.now) : nx, 0, {...m, past: true}); }
  for (const m of open) stops.push({...m, unknown: true});
  return stops;
}
// the time between two stops, none where one of them has no day of its own
function osGap(a, b) {
  if (isDate(a.d) && isDate(b.d)) return gapTxt(a.d, b.d);
  const ym = s => /^\d{4}-\d\d/.test(s.d || "") ? +s.d.slice(0, 4) * 12 + +s.d.slice(5, 7) : NaN, n = ym(b) - ym(a);
  return n > 0 ? monthsTxt(n) : "";
}
function monthsTxt(m) {
  if (m < 12) return m + " mies.";
  const y = Math.floor(m / 12), r = m % 12;
  return (y === 1 ? "1 rok" : y + (y < 5 ? " lata" : " lat")) + (r ? " " + r + " mies." : "");
}
function gapTxt(a, b) {
  const d = Math.round((D(b) - D(a)) / 864e5);
  if (d < 14) return d + (d === 1 ? " dzień" : " dni");
  if (d < 60) return Math.round(d / 7) + " tyg.";
  return monthsTxt(Math.round(d / 30.44));
}
W.os = it => {
  if (!(it.milestones || []).length) return "";
  const st = osStops(it);
  const body = `<ol class="ln" style="--n:${st.length}">${st.map((s, i) => { const nx = st[i + 1];
    const seg = nx ? `<i class="lseg ${nx.unknown ? "unk" : (s.past || s.now) && (nx.past || nx.now) ? "done" : ""}${it.run && nx.now ? " run" : ""}"><em>${it.run && nx.now ? "trwa" : nx.unknown ? "?" : osGap(s, nx)}</em></i>` : "";
    const fin = /koniec/.test(s.t || "");
    const dot = s.now ? `<span class="lnow"></span>`
      : `<span class="lst ${s.past ? "p" : s.unknown ? "q" : "f"}${fin ? " fin" : ""}"><span class="ms">${fin ? "sports_score" : MS[s.t]?.ic || "fork_right"}</span></span>`;
    const lab = s.now ? `<b>${fd(s.d, true)}</b>dziś` : `<b>${osLab(s)}</b>${H(s.n)}`;
    return `<li class="${s.now ? "now" : ""}"${s.now ? " data-now" : ""}>${seg}${dot}<span class="lt">${lab}</span></li>`; }).join("")}</ol>`;
  return `<section class="wg wbx wos">${sec("timeline", "Oś czasu")}<div class="osx">${body}</div></section>`;
};
// Opened where "dziś" is: on a phone the line starts scrolled so today sits two thirds across.
function fitOs(root = document) {
  root.querySelectorAll(".osx").forEach(x => { const t = x.querySelector("[data-now]"); if (!t || x.scrollWidth <= x.clientWidth) return;
    const r = t.getBoundingClientRect(), xr = x.getBoundingClientRect(); x.scrollLeft += r.left + r.width / 2 - xr.left - x.clientWidth * .66; });
}
// Kronika: a newspaper page; months as black section bars, each text a whole-row link to its author.
W.kronika = it => {
  const tl = it.timeline || [];
  if (!tl.length) return "";
  const byM = {}; for (const t of tl) (byM[t.d.slice(0, 7)] ||= []).push(t);
  const ms = Object.keys(byM).sort().reverse(), first = tl.at(-1).d;
  const DOW = ["niedziela", "poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota"];
  const mast = `<header class="kmast"><div class="kmt"><span class="kear">${H(it.town || "Tarnów")}<br>i okolice</span><b>Kronika</b><span class="kear">${artykuly(tl.length)}</span></div>
    <div class="kml"><span>${DOW[TODAY.getDay()]}, ${fd(todayKey(), true)}</span><span>${H(it.krl || "Utrudnienia w ruchu")}</span><span>od ${fd(first, true)}</span></div></header>`;
  return `<section class="wg wbx wkr kr-a">${mast}<p class="kczyt"><span class="ms">menu_book</span>Po pełne informacje zajrzyj na stronę autora.</p><div><ol class="ktl">
    ${ms.map(m => `<li class="kmh"><span>${MONN[+m.slice(5) - 1]} ${m.slice(0, 4)}</span></li>${byM[m].map(t => `<li class="k-${H(t.ty)}"><a class="kr" href="${H(t.u)}" target="_blank" rel="noopener"
      title="Otwórz u autora: ${H(host(t.u))}"><span class="kd"><span class="ms">${(TL[t.ty] || TL.ogolne).ic}</span></span><span class="kx"><span class="km1">${fd(t.d)} · <b>${H(t.s)}</b>${t.ty === "oficjalne" ? " · komunikat" : ""}</span>
      <span class="kt">${H(t.title)}</span></span><span class="ko">${favHTML(t.u, t.s, "fav kof")}<span class="kh">${H(host(t.u))}</span><span class="ms">open_in_new</span></span></a></li>`).join("")}`).join("")}
    <li class="kend"><span class="ms">flag</span>Pierwsza wzmianka · ${fd(first, true)}</li></ol></div></section>`;
};
// The construction-site board (tablica informacyjna budowy): yellow, black lettering, numbered fields.
W.tablica = it => {
  const v = it.invest || {}, from = it.from_text && isDate(it.from) && it.from.endsWith("-01") ? odText(it.from_text) : isDate(it.from) ? fd(it.from, true) : it.from_text;
  const rows = [["Rodzaj robót", it.what || it.title], ["Adres", it.place + (it.town && it.town !== "Tarnów" ? ", " + it.town : "")], ["Zakres", v.Zakres], ["Inwestor", v.Inwestor], ...(it.tab || []),
    ["Wykonawca", v.Wykonawca], ["Finansowanie", v.Finansowanie], ["Wartość", v["Wartość"]],
    ["Termin", from || isDate(it.to) ? `od ${from || "?"} do ${isDate(it.to) ? fd(it.to, true) + (it.status === "konczy" ? " (plan)" : "") : it.to_text || "?"}` : ""],
    ["Uwagi", v["Opóźnienie"] && "opóźnienie: " + v["Opóźnienie"]], ["Znane też jako", it.aka?.length && it.aka.join(", ")]].filter(r => r[1]);
  return `<section class="wg wtb" aria-label="Tablica informacyjna inwestycji"><div class="tb"><i class="sc s1"></i><i class="sc s2"></i><i class="sc s3"></i><i class="sc s4"></i>
    <div class="tb-h">Tablica informacyjna</div><ol>${rows.map(([k, x]) => `<li><span>${H(k)}:</span><b>${H(x)}</b></li>`).join("")}</ol>
    <div class="tb-f">stan na ${fd(it.updated || todayKey(), true)}</div></div></section>`;
};
// Kronika's nameplate: a textura font, only the letters of "Kronika" (a few KB), fetched the first time a detail opens.
let fontAsked = false;
function nameplateFont() {
  if (fontAsked) return; fontAsked = true;
  document.head.append(Object.assign(document.createElement("link"), {rel: "stylesheet",
    href: "https://fonts.googleapis.com/css2?family=Manufacturing+Consent&text=Kronika&display=swap"}));
}
// ---------- tooltips (one, fixed to the window: never clipped, never scrolls a card) ----------
let tip = null;
function tipShow(el) {
  tip ||= Object.assign(document.createElement("div"), {className: "utip", role: "tooltip"});
  document.body.append(tip);
  tip.textContent = el.dataset.tip; tip.hidden = false;
  const r = el.getBoundingClientRect(), w = Math.min(260, innerWidth - 16);
  tip.style.maxWidth = w + "px";
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  const left = Math.max(8, Math.min(innerWidth - tw - 8, r.left + r.width / 2 - tw / 2)), up = r.top - th - 10 > 8;
  tip.style.left = left + "px"; tip.style.top = (up ? r.top - th - 10 : r.bottom + 10) + "px";
  tip.style.setProperty("--ax", (r.left + r.width / 2 - left) + "px"); tip.classList.toggle("dn", !up);
}
function tipHide() { if (tip) tip.hidden = true; }
document.addEventListener("pointerover", e => { const g = e.target.closest?.("[data-tip]"); g ? tipShow(g) : tipHide(); });
document.addEventListener("focusin", e => { const g = e.target.closest?.("[data-tip]"); g ? tipShow(g) : tipHide(); });
addEventListener("scroll", tipHide, true);

// ---------- siren tests and the citizens' budget (informacje/miasto.py): the same widgets ----------
// DATA.syreny: one page, always there. DATA.budzety: a record per edition (newest first), each with a page of its own.
Object.assign(MS, {zgl: {ic: "edit_note"}, lista: {ic: "list_alt"}, glos: {ic: "how_to_vote"}, wyniki: {ic: "emoji_events"}, start_r: {ic: "construction"}});
const TYP = {syreny: {ic: "campaign", lab: "Syreny"}, budzet: {ic: "how_to_vote", lab: "Budżet obywatelski"}};
const isSyr = it => it.id === "syreny", isBud = it => /^budzet-/.test(it.id), typ = it => isSyr(it) ? TYP.syreny : TYP.budzet;
const daysTo = d => Math.round((D(d) - D(todayKey())) / 864e5);
const dni = n => n === 1 ? "dzień" : "dni";
const za = d => { const n = daysTo(d); return n === 0 ? "dziś" : n === 1 ? "jutro" : `za ${n} dni`; };
const zostalo = d => { const n = daysTo(d); return n === 0 ? "ostatni dzień" : n === 1 ? "został 1 dzień" : n < 5 ? `zostały ${n} dni` : `zostało ${n} dni`; };
const DOWN = ["niedziela", "poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota"];
const tileOf = s => { const d = D(s); return `<div class="wtile"><span>${MON[d.getMonth()]}</span><b>${d.getDate()}</b><span>${d.getFullYear()}</span></div>`; };

// --- sirens ---
const GDZIE = {tarnow: "Tarnów", powiat: "Powiat tarnowski", malopolska: "Małopolska", polska: "Cała Polska"};
// nothing shows before the day a test was announced (ogl); the nearest one first
const testNow = () => (DATA.syreny?.tests || []).filter(t => t.ogl <= todayKey() && t.d >= todayKey()).sort((a, b) => a.d < b.d ? -1 : 1)[0];
const godziny = t => t.from && t.to ? `od ${t.from} do ${t.to}` : t.from ? `od ${t.from}` : "godziny nie podano";
// --- citizens' budget: every edition by its own dates and results ---
// The stage of an edition today (the same rules as phase() in miasto.py)
const boPhase = (e, t = todayKey()) => e.projects?.length || e.results_date && t >= e.results_date ? "wyniki"
  : e.vote_from && e.vote_to && t >= e.vote_from && t <= e.vote_to ? "glos" : e.vote_to && t > e.vote_to ? "liczenie"
  : e.submit_to && t > e.submit_to ? "ocena" : e.submit_to && (!e.submit_from || t >= e.submit_from) ? "zgl" : "przed";
const boLive = e => { const p = boPhase(e); return p === "zgl" || p === "glos" || p === "wyniki" && !!e.results_date && daysTo(e.results_date) >= -30
  || p === "przed" && !!e.submit_from && daysTo(e.submit_from) <= 14; };
const zl = k => (k >= 1e6 ? (k / 1e6).toLocaleString("pl", {maximumFractionDigits: 2}) + " mln zł" : k >= 1000 ? (k / 1000).toLocaleString("pl", {maximumFractionDigits: 1}) + " tys. zł" : k + " zł");
const odm = (n, a, b, c) => n + " " + (n === 1 ? a : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? b : c);
const projekty = n => odm(n, "projekt", "projekty", "projektów"), glosow = n => odm(n, "głos", "głosy", "głosów"), osob = n => n.toLocaleString("pl") + " " + odm(n, "osoba", "osoby", "osób").split(" ")[1];
const wybrano = e => { const n = e.chosen || (e.projects || []).filter(p => p.s === "tak").length; return n ? (e.chosen_min ? "co najmniej " : "") + projekty(n) : ""; };
W.botermin = e => {
  const p = boPhase(e), box = (tiles, lab, big, small, st, chip) => `<section class="wbox wterm" style="${catVars("informacje")}">${tiles ? `<div class="wtiles">${tiles}</div>` : ""}<div class="wtx"><span class="plab">${lab}</span>
    <div class="wtime">${H(big)}</div><div class="wdate">${H(small)}</div></div><span class="wrel ${st}">${chip}</span></section>`;
  const span = (a, b) => (a ? tileOf(a) + `<span class="ms warr">arrow_forward</span>` : "") + tileOf(b);
  if (p === "wyniki") return box(e.results_date ? tileOf(e.results_date) : "", "Wyniki", wybrano(e) ? "wybrano " + wybrano(e) : "głosowanie zakończone",
    [e.voters ? "głosowało " + osob(e.voters) : "", "realizacja w " + e.year].filter(Boolean).join(" · "), "st-konczy", "rozstrzygnięty");
  if (p === "zgl") return box(span(e.submit_from, e.submit_to), "Zgłaszanie projektów", "do " + longDate(e.submit_to), zostalo(e.submit_to), "st-trwa", "trwa");
  if (p === "glos") return box(span(e.vote_from, e.vote_to), "Głosowanie", "do " + longDate(e.vote_to), zostalo(e.vote_to), "st-trwa", "trwa");
  const [d, lab] = p === "liczenie" ? [e.results_date, "Wyniki"] : p === "ocena" ? [e.vote_from || e.list_date, e.vote_from ? "Głosowanie" : "Lista projektów"] : [e.submit_from || e.vote_from, e.submit_from ? "Zgłaszanie projektów" : "Głosowanie"];
  return d ? box(tileOf(d), lab, (lab === "Wyniki" ? "" : "od ") + longDate(d), za(d), "", "wkrótce") : "";
};
W.bozasady = e => {
  const p = boPhase(e);
  if (p === "wyniki" || p === "liczenie") return "";
  const zakres = (a, b) => a && b ? `od ${zl(a)} do ${zl(b)}` : b ? "do " + zl(b) : "";
  const rows = (p === "glos" || p === "ocena" ? [
    e.votes_small && e.votes_large && {ic: "how_to_vote", a: glosow(e.votes_small + e.votes_large), b: `Na małe projekty: ${e.votes_small}, na duże: ${e.votes_large}`},
    e.min_age && {ic: "person", a: `Od ${e.min_age} lat`, b: "Dla mieszkańców Tarnowa"},
    {ic: "computer", a: "Przez internet", b: "Na bo.tarnow.pl"},
    e.pool && {ic: "payments", a: zl(e.pool), b: "Tyle jest do podziału"},
  ] : [
    zakres(e.small_min, e.small_max) && {ic: "payments", a: "Mały: " + zakres(e.small_min, e.small_max), b: e.small_pool ? "Osobna pula: " + zl(e.small_pool) : ""},
    zakres(e.large_min, e.large_max) && {ic: "stadium", a: "Duży: " + zakres(e.large_min, e.large_max), b: e.pool ? "Cały budżet: " + zl(e.pool) : ""},
    e.signatures && {ic: "signature", a: odm(e.signatures, "podpis", "podpisy", "podpisów"), b: "Mieszkańców Tarnowa"},
    e.submit_where && {ic: "location_on", a: "Gdzie złożyć", b: e.submit_where},
  ]).filter(Boolean);
  return rows.length ? `<section class="wg wbx">${sec("info", p === "glos" || p === "ocena" ? "Jak zagłosować" : "Jak zgłosić")}<div class="wchg">${rows.map(r =>
    `<div class="ch"><span class="chs"><span class="rs rsq bo"><span class="ms">${r.ic}</span></span></span><p><b>${H(r.a)}</b>${r.b ? `<span>${H(r.b)}</span>` : ""}</p></div>`).join("")}</div></section>` : "";
};
// what became of a winner (realizacja.py)
const BO_STAN = {gotowe: {ic: "task_alt", t: "gotowe"}, umowa: {ic: "construction", t: "umowa podpisana"}, przetarg: {ic: "gavel", t: "przetarg"}, off: {ic: "gavel", t: "przetarg unieważniony"},
  czeka: {ic: "hourglass_empty", t: "czeka na listę miasta"}, brak: {ic: "help", t: "brak informacji"}};
W.bowyniki = e => {
  if (!e.projects?.length) return "";
  const mx = Math.max(...e.projects.map(p => p.v)), known = e.projects.some(p => p.r);
  const li = (p, i) => `<li><span class="bn">${i + 1}</span><div><b title="${H(p.n)}">${H(p.sn || p.n)}</b><i style="--w:${p.v / mx * 100}%"></i><span>${glosow(p.v)} · ${zl(p.k)}</span></div></li>`;
  const stan = p => { const k = p.r?.s || (p.s === "czeka" ? "czeka" : known && !p.a ? "brak" : ""), {ic, t} = BO_STAN[k] || {}; return t ? `<em class="rp ${k}"><span class="ms">${ic}</span>${t}</em>` : ""; };
  // where it is from: the tender's notice and the articles, each with its site's icon
  const skad = p => [...(p.r ? [{u: p.r.u, s: "Zamówienia publiczne"}] : []), ...(p.a || [])].map(x => `<a href="${H(x.u)}" target="_blank" rel="noopener"${x.t ? ` title="${H(x.t)}"` : ""}>${favHTML(x.u, x.s)}${H(x.s)}${x.d ? `<small>${fd(x.d)}</small>` : ""}<span class="ms">open_in_new</span></a>`).join("");
  const won = (p, i) => `<li><span class="bn">${i + 1}</span><b title="${H(p.n)}">${H(p.sn || p.n)}</b>${stan(p)}${p.r ? `<p><strong>${H(p.r.t)}.</strong> ${H(p.r.f)}</p>` : ""}
    <p>${glosow(p.v)} · plan: ${zl(p.k)}</p>${p.r || p.a ? `<p class="m">${skad(p)}</p>` : ""}</li>`;
  const col = (h, l) => { const top = l.filter(p => p.s), rest = l.map((p, i) => p.s ? "" : li(p, i)).filter(Boolean), first = top.length ? 0 : 10;
    return `<div>${h ? `<h3>${h}</h3>` : ""}${top.length ? `<ol class="rl">${top.map(p => won(p, l.indexOf(p))).join("")}</ol>` : `<ol>${rest.slice(0, first).join("")}</ol>`}${rest.length > first ? `<details><summary>Pozostałe projekty (${rest.length - first})</summary><ol>${rest.slice(first).join("")}</ol></details>` : ""}</div>`; };
  const g = k => e.projects.filter(p => p.g === k);
  return `<section class="wg wbx">${sec("emoji_events", known ? "Co wygrało i co z tego powstało" : "Co wygrało")}${g("duze").length && g("male").length ? `<div class="bo-t" role="group" aria-label="Które projekty"><button type="button" aria-pressed="true">Duże projekty</button><button type="button" aria-pressed="false">Małe projekty</button></div>` : ""}<div class="bow">${g("duze").length || g("male").length ? col("Duże projekty", g("duze")) + col("Małe projekty", g("male")) : col("", e.projects)}</div></section>`;
};
const boSteps = e => ({milestones: [[e.submit_from, "zgl", "start zgłoszeń"], [e.submit_to, "zgl", "koniec zgłaszania"], [e.list_date, "lista", "lista projektów"], [e.vote_from, "glos", "start głosowania"],
  [e.vote_to, "glos", "ostatni dzień głosowania"], [e.results_date, "wyniki", "wyniki"], [`${e.year}-01-01`, "start_r", "rok realizacji"]].filter(m => m[0]).map(([d, t, n]) => ({d, t, n}))});
W.boinne = e => { const o = (DATA.budzety || []).filter(x => x.id !== e.id);
  return o.length ? `<section class="wg wbx">${sec("history", "Inne edycje")}<div class="edl">${o.map(x => `<a href="/${urlOf(x)}"><span><b>${x.year}</b><small>${boPhase(x) === "wyniki" ? "Wyniki i projekty" : "Terminy i zasady"}</small></span><span class="ms">arrow_forward</span></a>`).join("")}</div></section>` : ""; };

// --- the tiles: road works, elections, what is being built, the council, sirens, the budget. A picture each (web/kafle), the
// state of the day under it; each opens its own page. ---
const budgets = () => { const all = DATA.budzety || [], on = all.filter(boLive); return on.length ? on : all.slice(0, 1); };
// Elections: from three months before an announced one to its last round, hidden otherwise (owner, 26.12.2026). DATA.wybory: what the
// official journal announced (wybory.py; the same rule as on() there), so the next election comes by itself.
const voteNow = () => (DATA.wybory || []).find(e => { const d = D(e.d); d.setMonth(d.getMonth() - 3); return D(todayKey()) >= d && todayKey() <= e.end; });
// The council: its next session as it comes (rada/site.py, tile()), else the last one with results.
function radaTile() {
  const r = DATA.rada, on = r && r.next && r.next >= todayKey(), za_ = on ? za(r.next) : "";
  return r && {href: "jak-kto-glosowal/", img: "glosowania", ic: "how_to_vote", lab: "Rada Miejska", dot: on ? "trwa" : "quiet", h: "Jak kto głosował?", sub: "Radni, sesje i uchwały prostymi słowami",
    ...(on ? {st: r.next === todayKey() ? "Sesja dziś" : "Sesja " + za_, dd: r.next === todayKey() && r.godz ? r.godz : fd(r.next)} : {st: "Ostatnie wyniki", dd: fd(r.last)})};
}
function tiles() {
  const t = testNow(), v = voteNow(), second = v && todayKey() > v.d, day = v && (second ? v.end : v.d), out = [
    v && {href: "wybory/", img: "wybory", ic: "how_to_vote", lab: "Wybory", dot: "trwa", st: second ? "Druga tura " + za(day) : za(day).replace(/^./, c => c.toUpperCase()), dd: fd(day), h: "Gdzie głosuję?", sub: v.n},
    {href: "informacje/utrudnienia/", img: "utrudnienia", n: DATA.utrudnienia, ic: "construction", lab: "Drogi", dot: DATA.utrudnienia ? "trwa" : "quiet", st: DATA.utrudnienia ? "Teraz " + odm(DATA.utrudnienia, "miejsce", "miejsca", "miejsc") : "Dziś nic", h: "Utrudnienia w ruchu", sub: "Remonty, objazdy i zamknięte ulice"},
    {href: "co-tu-powstaje/", img: "powstaje", n: DATA.budowy, ic: "apartment", lab: "Budowy", dot: "trwa", st: DATA.budowy ? odm(DATA.budowy, "miejsce", "miejsca", "miejsc") : "Na mapie", h: "Co tu powstaje?", sub: "Mapa nowych budów w Tarnowie"},
    radaTile()].filter(Boolean);
  if (DATA.syreny) out.push({it: DATA.syreny, img: "syreny", ...(t ? {dot: "konczy", st: t.d === todayKey() ? "Test dziś" : "Test " + za(t.d), dd: t.from && t.to ? `${t.from} do ${t.to}` : fd(t.d), sub: "Zapowiedziany test: " + (GDZIE[t.where] || "Tarnów")}
    : {dot: "quiet", st: "Alarm czy test?", sub: "Co oznacza każdy dźwięk"}), h: "Dlaczego wyją syreny?"});
  for (const e of budgets()) { const p = boPhase(e), end = p === "zgl" ? e.submit_to : e.vote_to, pool = e.pool ? zl(e.pool) + " do podziału" : `Budżet ${e.year}`;
    out.push({it: e, img: "budzet", ...(p === "wyniki" ? {dot: "konczy", st: "Wyniki", dd: e.results_date ? fd(e.results_date) : "", h: `Budżet ${e.year}: co wygrało?`, sub: [wybrano(e), e.pool ? zl(e.pool) : ""].filter(Boolean).join(", ") || "Projekty i głosy"}
      : p === "zgl" || p === "glos" ? {dot: "trwa", st: "Trwa", dd: "do " + fd(end), h: p === "zgl" ? "Zgłoś swój projekt" : "Zagłosuj na projekty", sub: pool}
      : {dot: "quiet", st: "Wkrótce", dd: p === "przed" && e.submit_from ? "od " + fd(e.submit_from) : "", h: `Budżet obywatelski ${e.year}`, sub: "Terminy i zasady"})}); }
  return out;
}
const tile = x => `<a class="ucard utile" href="/${x.href || urlOf(x.it)}" style="${catVars("informacje")}"><div class="umap"><img src="/kafle/${x.img}${isDark() ? "-dark" : ""}.png" width="640" height="300" alt="" loading="lazy"></div>
    <span class="lbl"><span class="ms f">${x.ic || typ(x.it).ic}</span><span class="t">${x.lab || typ(x.it).lab}</span></span>
    <span class="ubody"><span class="ust"><i class="dot ${x.dot}"></i>${H(x.st)}${x.dd ? `<span class="dd">${H(x.dd)}</span>` : ""}</span><span class="ut">${H(x.h)}</span><span class="up">${H(x.sub)}</span></span></a>`;
// Their pages (informacja.js): the banner's words, the widgets of the wide column and of the narrow one, the main link.
function cityPage(it) {
  const S = isSyr(it), kr = W.kronika({...it, town: "Tarnów", krl: S ? "Syreny alarmowe" : "Budżet obywatelski"});
  return S ? {img: "syreny", kick: "Tarnów i okolice", h: "Dlaczego \nwyją syreny?", sub: "Alarm, odwołanie czy test: co oznacza każdy dźwięk i co wtedy zrobić.",
      main: "", side: kr, url: "https://www.gov.pl/web/mswia/alarmowanie-i-ostrzeganie", act: "Sygnały alarmowe na gov.pl"}
    : {img: "budzet", kick: "Tarnów", h: `Budżet \nobywatelski ${it.year}`, sub: boPhase(it) === "wyniki" ? "Co wygrało w głosowaniu, ile kosztuje i kiedy powstanie." : "Terminy, zasady i głosowanie na pomysły mieszkańców.",
      main: W.botermin(it) + W.bozasady(it) + W.bowyniki(it) + W.os(boSteps(it)) + W.boinne(it), side: kr, top: boPhase(it) === "glos",
      url: (it.timeline || []).find(t => t.ty === "oficjalne" && boPhase(it) === "wyniki")?.u || "https://bo.tarnow.pl/", act: boPhase(it) === "glos" ? "Zagłosuj" : boPhase(it) === "wyniki" ? "Wyniki na stronie miasta" : "Zasady na bo.tarnow.pl"};
}

// ---------- start ----------
const use = d => { DATA = {utrudnienia: d.utrudnienia || 0, syreny: d.syreny || null, budzety: d.budzety || [], budowy: d.budowy || 0, wybory: d.wybory || [], rada: d.rada || null}; return DATA; };
window.InfoWidgets = {W, MS, drawnOf, LINE, KIND, SIGNS, H, D, fd, isDate, longDate, odm, sec, statusTxt, posterHead, streetView, bboxOf, addLines, fitOs, nameplateFont, cityPage, use, testNow, godziny, GDZIE, tileOf, za};
if (INFO.lib) return;  // another page's widgets: nothing is fetched for it
fetch(INFO.json || "informacje.json").then(r => r.ok ? r.json() : {}).catch(() => ({})).then(d => {
  use(d); window.infoRefresh();
  if (window.INFO_LIST) {  // /informacje/: the section itself, under its own address
    if (location.protocol.startsWith("http")) history.replaceState(null, "", "/informacje/");
    document.getElementById("utr")?.scrollIntoView();
  }
});
})();
