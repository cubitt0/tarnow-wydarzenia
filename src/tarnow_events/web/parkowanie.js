"use strict";
/* /strefa-parkowania/ (parkowanie.py): does one pay for parking here? A street, an address, the reader's own place or a click on the map
   gives one answer, drawn as the sign that stands there; beside it the free spots the city's sensors count, asked for every five minutes. */
/*__SPRING__*/
/*__MOTYW__*/
document.fonts?.load('20px "Material Symbols Rounded"').finally(() => document.documentElement.classList.add("icons"));
fetch(document.body.dataset.json).then(r => r.json()).then(DANE => {
  const $ = s => document.querySelector(s), H = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]);
  const S = DANE.streets, KX = 71530, KY = 111320, [FROM, TO] = DANE.h, phone = () => innerWidth <= 800, LIVE = document.body.dataset.live;
  const fold = s => s.toLowerCase().replace(/ł/g, "l").normalize("NFD").replace(/[\u0300-\u036f]/g, ""), nat = (a, b) => a.localeCompare(b, "pl", {numeric: true});
  const clock = m => `${m / 60 | 0}:${String(m % 60).padStart(2, "0")}`, form = (n, a, b, c) => n === 1 ? a : n % 10 > 1 && n % 10 < 5 && !(n % 100 > 11 && n % 100 < 15) ? b : c;

  // ---------- when one pays: Tarnów's own clock, its working days ----------
  const now = () => new Date(new Date().toLocaleString("en-US", {timeZone: "Europe/Warsaw"})), OD = ["niedzieli", "poniedziałku", "wtorku", "środy", "czwartku", "piątku", "soboty"];
  function easter(y) { const a = y % 19, b = y / 100 | 0, c = y % 100, d = b >> 2, e = b % 4, g = (8 * b + 13) / 25 | 0, h = (19 * a + b - d - g + 15) % 30, i = c >> 2, k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7, m = (a + 11 * h + 22 * l) / 451 | 0, n = h + l - 7 * m + 114; return new Date(y, (n / 31 | 0) - 1, n % 31 + 1); }
  const FIXED = ["1-1", "1-6", "5-1", "5-3", "8-15", "11-1", "11-11", "12-24", "12-25", "12-26"];
  function holiday(d) { const n = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - easter(d.getFullYear())) / 864e5); return FIXED.includes(d.getMonth() + 1 + "-" + d.getDate()) || n === 0 || n === 1 || n === 60; }  // Easter, its Monday, Corpus Christi
  const paid = d => (d.getDay() || 7) <= DANE.days && !holiday(d);
  function next(d) { const n = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1); let k = 1; while (!paid(n)) { n.setDate(n.getDate() + 1); k++; } return [n, k]; }  // the next day one pays, and in how many days
  // a whole day free of charge, a weekend or a holiday: said above everything else
  const ON = ["w niedzielę", "w poniedziałek", "we wtorek", "w środę", "w czwartek", "w piątek", "w sobotę"];
  function freeDay() {
    const d = now(), e = $("#wolne"), day = paid(d) ? "" : d.toDateString(); if (e.dataset.d === day) return; e.dataset.d = day; e.hidden = !day; if (!day) return; const [n, k] = next(d);
    e.innerHTML = `<b>Dziś nie płacisz</b><span>${holiday(d) ? "Jest święto" : "Jest weekend"}, parkowanie w strefie jest za darmo. Znowu płatne ${k === 1 ? "jutro, " : ""}${ON[n.getDay()]}${k === 1 ? "," : ""} od\u00a0${clock(FROM)}.</span>`;
  }
  function when() {
    const d = now(), m = d.getHours() * 60 + d.getMinutes(), on = paid(d);
    if (on && m >= FROM && m < TO) return {pay: 1, left: TO - m};
    if (on && m < FROM) return {t: `Dziś płatne od ${clock(FROM)}.`};
    const [n, k] = next(d);
    return {t: `${on ? `Po ${clock(TO)}` : holiday(d) ? "W święta" : d.getDay() === 6 ? "W soboty" : "W niedziele"} się nie płaci. Znowu płatne ${k === 1 ? "jutro" : "od " + OD[n.getDay()]} od ${clock(FROM)}.`};
  }
  const cost = m => { let c = 0; for (let h = 0; m > 0; h++, m -= 60) c += DANE.st[Math.min(h, 3)] * Math.min(m, 60) / 60; return Math.max(DANE.min, Math.round(c)); }, zl = g => (g / 100).toFixed(2).replace(".", ",") + " zł";

  // ---------- where: metres to the streets' lines ----------
  const far = (a, b) => Math.hypot((a[0] - b[0]) * KX, (a[1] - b[1]) * KY);
  const seg = (p, a, b) => { const x = (p[0] - a[0]) * KX, y = (p[1] - a[1]) * KY, u = (b[0] - a[0]) * KX, v = (b[1] - a[1]) * KY, t = Math.max(0, Math.min(1, (x * u + y * v) / (u * u + v * v || 1))); return [Math.hypot(x - t * u, y - t * v), [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]]; };
  const near = (p, L) => { let r = [1e9]; for (const g of L || []) for (let i = 1; i < g.length; i++) { const s = seg(p, g[i - 1], g[i]); if (s[0] < r[0]) r = s; } return r; };
  const all = p => Object.entries(S).filter(([, s]) => !s.w).flatMap(([n, s]) => [["p", near(p, s.p)], ["o", near(p, s.o)]].filter(x => x[1][0] < 1e9).map(([k, [d, at]]) => ({n, k, d, at}))).sort((a, b) => a.d - b.d);
  const mid = g => g[g.length >> 1], long = L => L.reduce((a, b) => b.length > a.length ? b : a), inZone = (n, p) => !!S[n].p && near(p, S[n].p)[0] <= near(p, S[n].o)[0] + 1, freeHour = (n, p) => S[n].f && near(p, S[n].f)[0] < near(p, S[n].p)[0] + 5;
  const dist = m => m < 950 ? Math.max(10, Math.round(m / 10) * 10) + " m" : (m / 1000).toFixed(1).replace(".", ",") + " km";
  const PL = p => /^(Aleja|Plac|Rynek|Pasaż|Zakątek|Osiedle|Rondo)/.test(p) ? p : "ul. " + p;

  // ---------- the free spots now ----------
  let LOT = [], STAN = "", pop, at0 = null, again = null, state0 = "";  // at0: the answer's place; again: the answer given once more
  const lotRow = x => `<li><button type="button" data-lot="${H(x.n)}"><span>${H(x.n)}</span><em>${x.free}</em><small>z ${x.all}</small></button></li>`;
  async function live() {
    let d = null; try { const r = await fetch(LIVE); if (r.ok) d = await r.json(); } catch {}
    if (!d && LOT.length && Date.now() / 1000 - live.t < 900) return;  // one answer missed: the last one is still good
    const fresh = d && Date.now() / 1000 - d.t < 900; live.t = d?.t;
    LOT = fresh ? d.p.filter(x => x[3] !== null).map(([, n, a, free, lon, lat]) => ({n, all: a, free, at: [lon, lat]})).sort((a, b) => b.free - a.free) : [];
    STAN = fresh ? new Date(d.t * 1000).toLocaleTimeString("pl", {hour: "numeric", minute: "2-digit", timeZone: "Europe/Warsaw"}) : "";
    const open = $("#wl details")?.open; $("#wlk").hidden = $("#lgn").hidden = !LOT.length;
    $("#wl").innerHTML = LOT.length ? `<p class="sp-m">Liczą je czujniki miasta. Stan z ${STAN}.</p><ul class="sp-ul sp-wl">${LOT.slice(0, 5).map(lotRow).join("")}</ul>${LOT.length > 5 ? `<details class="sp-dt"${open ? " open" : ""}><summary>Pokaż wszystkie ${LOT.length}<span class="ms">expand_more</span></summary><ul class="sp-ul sp-wl">${LOT.slice(5).map(lotRow).join("")}</ul></details>` : ""}` : "";
    if ($("#spl") && at0) $("#spl").innerHTML = lots(at0);
    map?.getSource("l")?.setData(lotData());
  }
  async function bays() {  // single spots, only for a reader who looks closely
    if (!map?.getSource("b") || map.getZoom() < 15.6 || !LOT.length) return;
    try { const r = await fetch(LIVE + "/miejsca"); if (r.ok) map.getSource("b")?.setData(FC((await r.json()).b.map(([x, y, o]) => pt([x, y], {o})))); } catch {}
  }
  const lead = (at, to = "") => `<a href="https://www.google.com/maps/dir/?api=1&destination=${at[1]},${at[0]}" target="_blank" rel="noopener"${to ? ` aria-label="Prowadź: ${to}"` : ""}><span class="ms">navigation</span>Prowadź</a>`;
  const ride = (on, ic, b, t, at) => `<div class="sp-ro sp-rd"><button type="button" ${on}>${ic}<span><b>${b}</b>${t}</span></button>${lead(at, b)}</div>`;  // a place to drive to: itself shows it on the map
  function lots(p) { const x = LOT.map(x => ({...x, d: far(x.at, p)})).filter(x => x.free > 2 && x.d < 1000).sort((a, b) => a.d - b.d)[0]; return x ? ride(`data-lot="${H(x.n)}"`, `<em>${x.free}</em>`, H(x.n), `najbliższe wolne miejsca, ${dist(x.d)}`, x.at) : ""; }
  const popup = (at, html) => { pop?.remove(); pop = new maplibregl.Popup({offset: 14, closeButton: false}).setLngLat(at).setHTML(html).addTo(map); };
  function lot(n) {
    const x = LOT.find(x => x.n === n); if (!x || !map) return; if (phone()) $(".cp-map").scrollIntoView({block: "center"});
    map.easeTo({center: x.at, zoom: 16.3, duration: 600}); popup(x.at, `<b>${H(x.n)}</b>${x.free} ${form(x.free, "wolne miejsce", "wolne miejsca", "wolnych miejsc")} z ${x.all}, stan z ${STAN}${lead(x.at)}`);
  }

  // ---------- the answer ----------
  const P = `<path d="M1458.2 720.9H1366.3V244.3H1631.9C1680.4 250.1 1708.2 301.8 1708.2 331.3V504C1699.9 542.7 1673 581.9 1618.1 581.9H1458.2ZM1457.1 333.5V493.5H1611.3L1618.5 485.1V347.2L1606.3 333.5Z" fill-rule="evenodd" fill="#fff"/>`;
  const PLATE = `<rect x="1089.7" y="47.4" width="877" height="1093.6" rx="60" fill="#fff" stroke="#1c1b1a" stroke-width="5"/><rect x="1113" y="70" width="831" height="1047" rx="42" fill="none" stroke="#1c1b1a" stroke-width="16"/>`;
  const word = (t, y, s, c = "#1c1b1a", w = 750) => `<text x="1527" y="${y}" text-anchor="middle" font-family="Roboto Flex" font-weight="${w}" font-size="${s}" fill="${c}">${t}</text>`;
  const HOURS = `${DANE.days === 5 ? "pn–pt" : DANE.days === 6 ? "pn–sb" : "codziennie"} ${clock(FROM).replace(":00", "")}–${clock(TO).replace(":00", "")}`;
  // 1: the zone's sign (D-44), 0: the zone's end (D-45), 2: it depends
  const SIGN = k => `<svg viewBox="1087 45 882 1098" ${k === 2 ? 'aria-hidden="true"' : `role="img" aria-label="${k ? "Znak: strefa płatnego parkowania" : "Znak: koniec strefy"}"`}>${PLATE}<rect x="1209" y="167" width="636" height="${k === 2 ? 853 : 635}" rx="34" fill="${k ? "#00339a" : "#a7a7a7"}"/>`
    + (k === 2 ? word("?", 830, 680, "#fff", 900) : P + (k ? word("Postój płatny", 935, 104) + word(HOURS, 1052, 104) : `<clipPath id="kz"><rect x="1121" y="78" width="815" height="1031" rx="34"/></clipPath><path d="M1130 1190L1960 145" clip-path="url(#kz)" stroke="#fff" stroke-width="172"/><path d="M1130 1190L1960 145" clip-path="url(#kz)" stroke="#d40000" stroke-width="150"/>`)) + "</svg>";
  const od = $("#od"), inp = $("#q"); let map = null, me = null, marks = [];
  const row = ({ic, b, t, go, c = ""}) => `<${go ? 'button type="button"' : "div"} class="sp-ro ${c}"${go ? ` data-go="${go}"` : ""}><span class="ms">${ic}</span><span><b>${b}</b>${t}</span>${go ? `<span class="ms sp-go">location_on</span>` : ""}</${go ? "button" : "div"}>`;
  function outside(p) { const [n, d, at] = Object.entries(S).filter(([, s]) => s.o && s.r && !s.w).map(([n, s]) => [n, ...near(p, s.o)]).sort((a, b) => a[1] - b[1])[0]; return row({ic: "directions_walk", b: H(PL(n)), t: `najbliżej poza strefą, ${dist(d)}`, go: at, c: "sp-ok"}); }
  function meter(p) { const [n, x, y, d] = DANE.meters.map(m => [...m, far(m.slice(1), p)]).sort((a, b) => a[3] - b[3])[0] || []; return d < 500 ? ride(`data-go="${x},${y}"`, `<i class="sp-m"></i>`, "Parkomat: " + H(n), `najbliższy, ${dist(d)}`, [x, y]) : ""; }
  function prices(left) { const L = [[30, "30 min"], [60, "1 godz."], [120, "2 godz."], [180, "3 godz."]].filter(x => !left || x[0] < left).slice(0, 3); L.push(left ? [left, "do " + clock(TO)] : [180, "3 godz."]); return `<dl style="grid-template-columns:repeat(${L.length},1fr)">${L.map(([m, t]) => `<div><dt>${t}</dt><dd>${zl(cost(m))}</dd></div>`).join("")}</dl>`; }
  // one who pays at the place asked about needs first how to pay and how much: these two cards then stand right beneath the answer
  const CARDS = [...$("#re").children], [PAY, COST] = ["#jak", "#ile"].map(s => $(s).closest("section"));
  function first(pay, cost) {
    const on = pay !== undefined; $("#jak").innerHTML = pay || ""; $("#ile").innerHTML = cost || ""; $("#jakw").textContent = pay ? "Albo w aplikacji:" : "W parkomacie albo w aplikacji:";
    if (on !== ($("#naj").children.length > 0)) on ? $("#naj").append(PAY, COST) : $("#re").append(...CARDS);
  }
  const top = () => { $(".cp-main").classList.add("sp-sz"); $(".sp-q").scrollIntoView({block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"}); };  // after a search the answer is at the top of the screen
  function say({ok, h, ad, wy, more = "", pay, cost}) { first(pay, cost); od.hidden = false; od.innerHTML = `<button class="sp-od-x" type="button" aria-label="Zamknij"><span class="ms">close</span></button><div class="sp-od-t">${SIGN(ok)}<div><h2>${h}</h2><span class="sp-ad">${ad}</span><span class="sp-wy">${wy}</span></div></div>${more}`; }
  function answer(n, at, lab) {
    const w = when(), ad = H(lab), live = `<div id="spl">${lots(at)}</div>`; at0 = at; state0 = w.t || "pay";
    if (!inZone(n, at)) return say({ok: 0, h: "Nie płacisz", ad, wy: `Poza strefą płatnego parkowania. Strefa zaczyna się ${dist(near(at, [DANE.ring, ...DANE.ext])[0])} stąd.`});
    const f = freeHour(n, at), fr = f ? row({ic: "timer", b: "Pierwsza godzina za darmo", t: "weź z parkomatu bilet zerowy, dalej płatne jak wszędzie", c: "sp-ok"}) : "";
    if (!w.pay) say({ok: 1, h: "Teraz nie płacisz", ad, wy: "To miejsce jest w strefie. " + w.t, more: live + fr, pay: meter(at), cost: f ? "" : `<p class="sp-m">Teraz za darmo. W płatnych godzinach postój kosztuje:</p>` + prices()});
    else say({ok: 1, h: f ? "Płacisz po godzinie" : "Tak, tu płacisz", ad, wy: `Dziś płatne do ${clock(TO)}.`, more: fr + live, pay: meter(at), cost: (f ? "" : prices(w.left)) + outside(at)});
  }
  function verdict(n, at, lab) { again = () => answer(n, at, lab); again(); show(at, n, inZone(n, at)); }
  function street(n) {
    const s = S[n];
    if (!(s.p && s.o && Object.keys(s.a || {}).length)) { const L = s.p || s.o; return verdict(n, L ? mid(long(L)) : s.c, PL(n)); }
    const a = Object.entries(s.a).sort((x, y) => nat(x[0], y[0])), yes = a.filter(([, p]) => inZone(n, p)), ex = [yes[yes.length >> 1], a.find(x => !yes.includes(x))].filter(Boolean); again = at0 = null;
    say({ok: 2, h: "Zależy od numeru", ad: H(PL(n)), wy: "Tylko część tej ulicy jest w strefie. Na mapie jest niebieska.", more: `<div class="sp-tb">${ex.map(([k]) => `<button type="button" data-a="${H(n)}|${H(k)}">${H(n.split(" ").at(-1) + " " + k)}<small>${yes.some(x => x[0] === k) ? "w strefie" : "poza strefą"}</small></button>`).join("")}<button type="button" data-nr="${H(n)}">Wpisz numer domu<span class="ms sp-go">edit</span></button></div>`}); show(null, n, 1);
  }
  // a number the city's register lacks stands by the nearest one of its side of the street
  function beside(n, k) { const no = parseInt(k), [q, d] = Object.keys(S[n].a || {}).map(x => [x, Math.abs(parseInt(x) - no)]).filter(x => x[1] % 2 === 0 && x[1] <= 6).sort((a, b) => a[1] - b[1])[0] || []; return d >= 0 ? S[n].a[q] : null; }
  const place = (n, k) => S[n].a?.[k] || beside(n, k) || S[n].c || mid(long(S[n].p || S[n].o));
  function address(n, k) { inp.value = n + " " + k; $("#qx").hidden = false; verdict(n, place(n, k), PL(n).replace(/^ul\. /, "") + " " + k); }
  function here(p, acc) {
    me = p; again = at0 = null; const a = all(p);
    if (!a.length || a[0].d > 400) { say({ok: 0, h: "Nie płacisz", ad: "Jesteś poza Tarnowem", wy: "Sprawdzamy tylko strefę w Tarnowie. W innym mieście mogą być inne zasady."}); return show(p, null); }
    const c = a.filter(x => x.d < Math.max(12, a[0].d + Math.min(acc, 60) * .6)), u = c.filter((x, i) => c.findIndex(y => y.n === x.n) === i).slice(0, 3);
    if (c.some(x => x.k === "p") && c.some(x => x.k === "o")) {
      const t = u.some(x => x.k !== u[0].k) ? u : [u[0], c.find(x => x.k !== u[0].k)];
      say({ok: 2, h: "Jesteś na granicy", ad: "Przy której ulicy parkujesz?", wy: `Telefon zna Twoje położenie z dokładnością do ${Math.round(acc)} m.`, more: `<div class="sp-tb">${t.map(x => `<button type="button" data-at="${H(x.n)}|${x.at}">${H(PL(x.n))}<small>${x.k === "p" ? "w strefie" : "poza strefą"}</small></button>`).join("")}</div>`}); return show(p, null);
    }
    verdict(a[0].n, a[0].at, PL(a[0].n));
  }

  // ---------- the map ----------
  const line = L => ({type: "Feature", properties: {}, geometry: {type: "MultiLineString", coordinates: L || []}}), FC = features => ({type: "FeatureCollection", features}), pt = (at, properties) => ({type: "Feature", properties, geometry: {type: "Point", coordinates: at}});
  const lotData = () => FC(LOT.map(x => pt(x.at, {n: x.n, f: x.free, q: x.free / x.all})));
  const pin = yes => `<svg viewBox="0 0 34 44"><path d="M17 43C9 31 1 26 1 16.5A16 16 0 0 1 33 16.5C33 26 25 31 17 43Z" fill="${yes ? "#00339a" : "#5e5a55"}" stroke="#fff" stroke-width="2"/><text x="17" y="24" text-anchor="middle" font-family="Roboto Flex" font-weight="900" font-size="21" fill="#fff">P</text>${yes ? "" : `<path d="M8 26L26 8" stroke="#ff5a4d" stroke-width="4"/>`}</svg>`;
  function show(at, n, yes) {
    marks.forEach(m => m.remove()); marks = []; pop?.remove(); if (!map) return;
    const s = n && S[n], put = () => map.getSource("sel")?.setData(FC(s ? ["p", "o"].filter(k => s[k]).map(k => ({...line(s[k]), properties: {k}})) : [])); show.put = put; put();
    if (me || at) { const e = document.createElement("div"); e.className = me ? "sp-ja" : "sp-pin"; if (!me) e.innerHTML = pin(yes); marks.push(new maplibregl.Marker({element: e, anchor: me ? "center" : "bottom"}).setLngLat(me || at).addTo(map)); map.easeTo({center: me || at, zoom: 16, duration: 700}); }
    else if (s) { const b = new maplibregl.LngLatBounds(); [...(s.p || []), ...(s.o || [])].flat().forEach(p => b.extend(p)); map.fitBounds(b, {padding: phone() ? 50 : 60, maxZoom: 16, duration: 700}); }
  }
  const METER = `<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 22 22"><rect x="1" y="1" width="20" height="20" rx="6" fill="#00339a" stroke="#fff" stroke-width="1.6"/><path d="M8 4.8H14A1.2 1.2 0 0 1 15.2 6V12A1.2 1.2 0 0 1 14 13.2H12V17.4H10V13.2H8A1.2 1.2 0 0 1 6.8 12V6A1.2 1.2 0 0 1 8 4.8ZM8.6 6.6V9H13.4V6.6Z" fill="#fff" fill-rule="evenodd"/></svg>`;
  function layers() {
    if (map.getSource("z")) return; const D = pageTheme.dark(), c = D ? "#8ab4ff" : "#0b57d0", g = D ? "#c7adff" : "#7b3fc4", w = (a, b) => ["interpolate", ["exponential", 2], ["zoom"], 12, a, 17, b];
    if (!D) for (const [id, p] of Object.entries(SPRING)) if (map.getLayer(id)) for (const [k, v] of Object.entries(p)) try { map.setPaintProperty(id, k, v); } catch {}
    const lab = map.getStyle().layers.find(l => l.type === "symbol")?.id, add = l => map.addLayer(l, lab), src = (id, data) => map.addSource(id, {type: "geojson", data}), R = {"line-cap": "round", "line-join": "round"};
    src("z", {type: "Feature", properties: {}, geometry: {type: "Polygon", coordinates: [DANE.ring]}}); src("e", line(DANE.ext)); src("f", line(Object.values(S).flatMap(s => s.f || []))); src("sel", FC([])); src("b", FC([])); src("l", lotData()); src("m", FC(DANE.meters.map(([n, x, y]) => pt([x, y], {n}))));
    add({id: "z", type: "fill", source: "z", paint: {"fill-color": c, "fill-opacity": D ? .2 : .17}});
    add({id: "e0", type: "line", source: "e", layout: {"line-join": "round"}, paint: {"line-color": c, "line-width": w(3, 26), "line-opacity": ["interpolate", ["linear"], ["zoom"], 13.5, .9, 15.5, .3]}});
    add({id: "e1", type: "line", source: "e", minzoom: 14.5, layout: {"line-join": "round"}, paint: {"line-color": c, "line-gap-width": w(3, 26), "line-width": 2.5}});
    add({id: "zl", type: "line", source: "z", layout: R, paint: {"line-color": c, "line-width": w(2.5, 4)}});
    add({id: "f", type: "line", source: "f", layout: R, paint: {"line-color": g, "line-width": w(3, 14), "line-opacity": .9}});
    for (const [id, k, col] of [["so", "o", D ? "#cbc6c0" : "#5e5a55"], ["sp", "p", D ? "#c3d7ff" : "#00339a"]]) add({id, type: "line", source: "sel", filter: ["==", ["get", "k"], k], layout: R, paint: {"line-color": col, "line-width": w(3.5, 11), "line-opacity": .85}});
    map.addLayer({id: "b", type: "circle", source: "b", minzoom: 15.8, paint: {"circle-radius": w(1, 6), "circle-color": ["case", ["==", ["get", "o"], 0], "#1f8a4c", D ? "#8b8680" : "#9a948c"], "circle-stroke-color": "#fff", "circle-stroke-width": 1.5}});
    const img = new Image(44, 44); img.onload = () => { if (!map.getSource("m") || map.hasImage("meter")) return; map.addImage("meter", img, {pixelRatio: 2}); map.addLayer({id: "m", type: "symbol", source: "m", minzoom: 14.6, layout: {"icon-image": "meter", "icon-allow-overlap": true, "icon-size": ["interpolate", ["linear"], ["zoom"], 14.6, .6, 16, 1]}}, "l"); };
    img.src = "data:image/svg+xml," + encodeURIComponent(METER);
    map.addLayer({id: "l", type: "circle", source: "l", paint: {"circle-radius": ["interpolate", ["linear"], ["zoom"], 12, 4, 13.4, 8, 14, 13, 16, 16], "circle-color": ["case", ["<", ["get", "f"], 3], "#c62828", ["<", ["get", "q"], .3], "#f2b01e", "#1f8a4c"], "circle-stroke-color": "#fff", "circle-stroke-width": 2}});
    map.addLayer({id: "ln", type: "symbol", source: "l", minzoom: 13.3, layout: {"text-field": ["to-string", ["get", "f"]], "text-font": ["Noto Sans Bold"], "text-size": ["interpolate", ["linear"], ["zoom"], 13.4, 10, 14, 13, 16, 16], "text-allow-overlap": true, "text-ignore-placement": true}, paint: {"text-color": ["case", ["all", [">", ["get", "f"], 2], ["<", ["get", "q"], .3]], "#1c1b1a", "#fff"]}});
    show.put?.(); bays();
  }
  const B = DANE.ring.concat(DANE.ext.flat()).reduce((b, p) => [[Math.min(b[0][0], p[0]), Math.min(b[0][1], p[1])], [Math.max(b[1][0], p[0]), Math.max(b[1][1], p[1])]], [[99, 99], [0, 0]]), fit = () => ({padding: phone() ? 14 : 40});
  try {
    map = new maplibregl.Map({container: "cpMap", style: pageTheme.style(), bounds: B, fitBoundsOptions: fit(), attributionControl: {compact: true}, cooperativeGestures: phone(), locale: pageTheme.words});
    if (!phone()) map.addControl(new maplibregl.NavigationControl({showCompass: false}), "bottom-right");
    map.on("style.load", layers); pageTheme.follow(map); map.getCanvas().style.cursor = "pointer";
    map.on("moveend", bays); map.on("zoom", () => $("#lgm").hidden = map.getZoom() < 14.6);
    map.on("click", e => {
      const on = l => map.getLayer(l) && map.queryRenderedFeatures([[e.point.x - 8, e.point.y - 8], [e.point.x + 8, e.point.y + 8]], {layers: [l]})[0], l = on("l"), m = !l && on("m"); if (l) return lot(l.properties.n);
      if (m) { const at = m.geometry.coordinates; return popup(at, `<b>Parkomat</b>${H(m.properties.n)}${lead(at)}`); }
      const p = [e.lngLat.lng, e.lngLat.lat], a = all(p)[0]; me = null; if (a && a.d < 60) { inp.value = ""; $("#qx").hidden = true; verdict(a.n, a.at, PL(a.n)); }
    });
  } catch { map = null; }  // no WebGL: the search answers without a map

  // ---------- the search ----------
  const box = $("#sug"), IX = Object.keys(S).map(n => ({n, w: fold(n).split(/[\s-]+/)})); let sug = [], cur = -1;
  const shut = () => { box.hidden = true; inp.setAttribute("aria-expanded", "false"); inp.removeAttribute("aria-activedescendant"); };
  function find(q) {
    const m = fold(q).replace(/^(ul|al|pl)(\.\s*|\s+)/, "").split(/[\s,]+/).filter(Boolean); if (!m.length) return [];
    const hit = ws => IX.filter(x => ws.every(w => x.w.some(y => y.startsWith(w)))).sort((a, b) => !!S[b.n].p - !!S[a.n].p || a.n.length - b.n.length);
    const L = hit(m); if (L.length) return L.slice(0, 7).map(x => ({n: x.n})); const no = m.at(-1); if (m.length < 2 || !/^\d/.test(no)) return [];
    const B = hit(m.slice(0, -1)).slice(0, 5), K = B.flatMap(x => Object.keys(S[x.n].a || {}).filter(k => fold(k).startsWith(no)).sort(nat).slice(0, 6).map(k => ({n: x.n, k}))).sort((a, b) => (fold(b.k) === no) - (fold(a.k) === no));
    // no such number: it is answered from beside it; where nothing stands near it, by the street, which may be in the zone only partly
    const own = K.some(x => fold(x.k) === no) ? [] : B.map(x => S[x.n].p && S[x.n].o && !beside(x.n, no) ? {n: x.n} : {n: x.n, k: no.toUpperCase()});
    return [...own.slice(0, K.length ? 1 : 7), ...K].slice(0, 7);
  }
  const where = x => { const s = S[x.n]; return (x.k ? inZone(x.n, place(x.n, x.k)) : s.p && !s.o) ? "w strefie" : !x.k && s.p ? "częściowo" : "poza strefą"; };
  function draw() { cur = -1; sug = find(inp.value); $("#qx").hidden = !inp.value; if (!inp.value.trim()) return shut(); box.hidden = false; inp.setAttribute("aria-expanded", "true"); box.innerHTML = sug.map((x, i) => `<li role="option" id="s${i}" data-i="${i}">${H(PL(x.n) + (x.k ? " " + x.k : ""))}<small>${where(x)}</small></li>`).join("") || `<li class="sp-no">Nie ma takiej ulicy w Tarnowie</li>`; }
  function pick(x) { if (!x) return; me = null; shut(); inp.blur(); if (x.k) address(x.n, x.k); else { inp.value = x.n; $("#qx").hidden = false; street(x.n); } top(); }
  inp.oninput = draw; inp.onfocus = () => inp.value && od.hidden && draw();
  inp.onkeydown = e => {
    if (e.key === "Enter") { e.preventDefault(); if (box.hidden) draw(); pick(sug[Math.max(0, cur)]); } else if (e.key === "Escape") shut();
    else if (/^Arrow(Up|Down)$/.test(e.key) && sug.length) { e.preventDefault(); cur = (cur + (e.key === "ArrowDown" ? 1 : -1) + sug.length) % sug.length; [...box.children].forEach((l, i) => { l.classList.toggle("on", i === cur); l.setAttribute("aria-selected", i === cur); }); box.children[cur].scrollIntoView({block: "nearest"}); inp.setAttribute("aria-activedescendant", "s" + cur); }
  };
  function clear() { first(); $(".cp-main").classList.remove("sp-sz"); od.hidden = true; od.innerHTML = ""; inp.value = ""; $("#qx").hidden = true; me = again = at0 = null; shut(); show(); map?.fitBounds(B, {...fit(), duration: 0}); }
  const toast = t => { const e = $("#toast"); e.textContent = t; e.classList.add("show"); setTimeout(() => e.classList.remove("show"), 3500); };
  $("#qx").onclick = () => { clear(); inp.focus(); };
  $(".sp-loc").onclick = () => navigator.geolocation ? navigator.geolocation.getCurrentPosition(p => { inp.value = ""; $("#qx").hidden = true; here([p.coords.longitude, p.coords.latitude], p.coords.accuracy); top(); }, () => toast("Nie znamy Twojego położenia. Wpisz ulicę."), {enableHighAccuracy: true, timeout: 10000}) : toast("Wpisz ulicę");
  document.addEventListener("click", e => {
    const l = e.target.closest("#sug [data-i]"); if (l) return pick(sug[l.dataset.i]); if (!e.target.closest(".sp-q")) shut();
    const b = e.target.closest("[data-a],[data-nr],[data-at],[data-go],[data-s],[data-lot],.sp-od-x"); if (!b) return; const d = b.dataset;
    if (b.matches(".sp-od-x")) clear(); else if (d.a) { const [n, k] = d.a.split("|"); address(n, k); top(); } else if (d.lot) lot(d.lot); else if (d.nr) { inp.value = d.nr + " "; inp.focus(); }
    else if (d.at) { const [n, p] = d.at.split("|"); verdict(n, p.split(",").map(Number), PL(n)); top(); }
    else if (d.go) { if (phone()) $(".cp-map").scrollIntoView({block: "center"}); map?.easeTo({center: d.go.split(",").map(Number), zoom: 16.5, duration: 700}); }
    else if (d.s) { me = null; inp.value = d.s; $("#qx").hidden = false; verdict(d.s, mid(long(S[d.s].f)), PL(d.s)); top(); }
  });
  const look = () => { if (!document.hidden && Date.now() / 1000 - (live.t || 0) > 300) live().then(bays); };  // the count is made anew every five minutes
  freeDay(); live(); setInterval(() => { look(); freeDay(); if (!document.hidden && again && state0 !== (when().t || "pay")) again(); }, 60000);
  document.addEventListener("visibilitychange", () => { look(); freeDay(); });
});
