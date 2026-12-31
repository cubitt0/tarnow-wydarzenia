// /informacje/syreny/ and /informacje/budzet-obywatelski/ (informacje/site.py): a banner and Informacje's widgets, drawn by
// informacje.js, loaded after this file as a library (INFO.lib). What that file takes from the calendar's page is given here first.
"use strict";
window.INFO = {lib: true};
const MONTHS_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia"];
const todayKey = () => new Date().toLocaleDateString("sv", {timeZone: "Europe/Warsaw"});
const catVars = () => "";  // the page's own colour is set on its body
const favHTML = (url, name, cls = "fav") => { let h = ""; try { h = new URL(url).hostname.replace(/^www\./, ""); } catch {}
  return `<img class="${cls}" src="/ikony/${encodeURIComponent(h)}.png" alt="" loading="lazy" onerror="this.remove()">`; };
/*__MOTYW__*/
// ---------- the sirens ----------
// Flat drawings as on the tiles: white and yellow on the ground colour (--c). 120 x 120.
const Y = "#ffd23f", pic = (body, cls = "") => `<svg class="pic ${cls}" viewBox="0 0 120 120" aria-hidden="true">${body}</svg>`;
const HORNS = `<path d="M54 44 31 33q-4-2-4 3v40q0 5 4 3l23-11zM66 44l23-11q4-2 4 3v40q0 5-4 3L66 68z" fill="${Y}"/><rect x="49" y="38" width="22" height="36" rx="7" fill="#fff"/><rect x="54" y="26" width="12" height="9" rx="4" fill="#fff" opacity=".75"/><path d="M55 74h10v46H55z" fill="#fff" opacity=".75"/>`;
const PICS = {
  siren: pic(`<g fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round"><path d="M102 40q8 16 0 32M18 40q-8 16 0 32"/><path d="M113 31q12 25 0 50M7 31q-12 25 0 50" opacity=".55"/></g>${HORNS}`),
  quiet: pic(`${HORNS}<g fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"><path d="M92 8h16L92 26h16"/><path d="M78 6h9L78 16h9" opacity=".6"/></g>`),
  fire: pic(`<path d="M8 40h62M8 28h62M18 28v12M32 28v12M46 28v12M60 28v12" stroke="${Y}" stroke-width="5" stroke-linecap="round"/><rect x="6" y="48" width="66" height="40" rx="6" fill="#fff"/><path d="M76 88V42h20q6 0 9 6l9 18q2 4 2 8v14z" fill="#fff"/><path d="M84 50h11l8 17H84z" fill="var(--c)"/><rect x="82" y="30" width="14" height="10" rx="4" fill="${Y}"/><path d="M6 64h66v8H6z" fill="${Y}"/><g fill="#fff" stroke="var(--c)" stroke-width="6"><circle cx="28" cy="91" r="13"/><circle cx="94" cy="91" r="13"/></g>`),
  clock: pic(`<circle cx="60" cy="50" r="42" fill="#fff"/><path d="M60 16v6M60 78v6M26 50h6M88 50h6" stroke="var(--c)" stroke-width="5" stroke-linecap="round"/><path d="M60 50V28M60 50l10 18" stroke="#1c1b1a" stroke-width="7" stroke-linecap="round"/><circle cx="60" cy="50" r="6" fill="${Y}"/>`),
  calm: pic(`${HORNS}<circle cx="91" cy="88" r="23" fill="${Y}" stroke="var(--c)" stroke-width="5"/><path d="m80 88 8 8 14-16" fill="none" stroke="#1c1b1a" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>`),
  drill: pic(`<rect x="24" y="20" width="72" height="90" rx="10" fill="#fff"/><rect x="43" y="10" width="34" height="20" rx="7" fill="${Y}"/><g fill="none" stroke="var(--c)" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"><path d="m35 48 5 5 9-10M35 70l5 5 9-10M35 92l5 5 9-10"/><path d="M59 50h25M59 72h25M59 94h15" opacity=".45"/></g>`),
  service: pic(`<rect x="22" y="26" width="18" height="12" rx="4" fill="#fff" opacity=".75"/><rect x="80" y="26" width="18" height="12" rx="4" fill="#fff" opacity=".75"/><rect x="10" y="36" width="100" height="66" rx="12" fill="#fff"/><path d="M65 42 42 73h15l-4 24 25-33H62z" fill="${Y}" stroke="var(--c)" stroke-width="4" stroke-linejoin="round"/>`),
  phone: pic(`<rect x="30" y="6" width="60" height="108" rx="12" fill="#fff"/><rect x="36" y="18" width="48" height="80" rx="4" fill="var(--c)"/><rect x="18" y="30" width="84" height="34" rx="9" fill="${Y}"/><path d="M33 38v11M33 56v.5" stroke="#1c1b1a" stroke-width="6" stroke-linecap="round"/><path d="M46 42h44M46 53h30" stroke="#1c1b1a" stroke-width="5" stroke-linecap="round"/>`),
  radio: pic(`<path d="M30 40 88 10" stroke="#fff" stroke-width="5" stroke-linecap="round"/><rect x="8" y="38" width="104" height="68" rx="12" fill="#fff"/><circle cx="38" cy="72" r="20" fill="var(--c)"/><circle cx="38" cy="72" r="8" fill="#fff"/><rect x="68" y="52" width="34" height="14" rx="4" fill="${Y}"/><circle cx="75" cy="86" r="7" fill="var(--c)"/><circle cx="95" cy="86" r="7" fill="var(--c)"/>`),
  sms: pic(`<path d="M18 14h64q10 0 10 10v26q0 10-10 10H40L22 76V60h-4Q8 60 8 50V24q0-10 10-10z" fill="#fff"/><path d="M26 30h48M26 44h30" stroke="var(--c)" stroke-width="6" stroke-linecap="round"/><path d="M52 68h50q10 0 10 10v16q0 10-10 10h-2v14l-16-14H52q-10 0-10-10V78q0-10 10-10z" fill="${Y}"/><path d="m66 86 8 8 14-15" fill="none" stroke="#1c1b1a" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>`),
  no112: pic(`<circle cx="60" cy="60" r="52" fill="#fff"/><text x="60" y="76" text-anchor="middle" font-size="44" font-weight="900" fill="#1c1b1a" style="font-family:var(--font);font-stretch:70%">112</text><path d="M24 97 97 24" stroke="var(--c)" stroke-width="16"/><path d="M24 97 97 24" stroke="${Y}" stroke-width="8" stroke-linecap="round"/>`),
};
// Every sound: how long, how it sounds, what it means, what to do. Lengths: Dz.U. 2025 poz. 645, annex; meaning and
// advice: the fire service's guide for residents (17.09.2026); the short one: the city's notice of 25.11.2026.
const SOUNDS = [
  {k: "osp", p: "fire", n: "Wezwanie straży pożarnej", ile: "3 minuty z przerwami", q: "Faluje, ale z ciszą pomiędzy", a: "Straż pożarna", br: "Dźwięk narasta i opada trzy razy. Między nimi jest po 30 sekund ciszy.",
    zn: "Strażacy są wzywani do akcji, na przykład do pożaru lub wypadku. To nie alarm dla mieszkańców.", zr: "Nic nie musisz robić. Ustąp drogi wozom strażackim."},
  {k: "mod", p: "siren", n: "Alarm dla ludności", ile: "3 minuty", q: "Faluje bez przerw", a: "Alarm", br: "Dźwięk cały czas faluje, raz wyższy, raz niższy. Nie ma przerw.",
    zn: "Jest zagrożenie. Sama syrena nie mówi jakie, to podaje dopiero komunikat.", zr: "Sprawdź Alert RCB w telefonie, lokalne radio lub telewizję i zrób to, co zalecają.", act: 1},
  {k: "ciag", p: "calm", n: "Odwołanie alarmu", ile: "3 minuty", q: "Równy ton, 3 minuty", a: "Odwołanie alarmu", br: "Jeden równy ton, bez falowania i bez przerw.",
    zn: "Alarm się skończył.", zr: "Dalej słuchaj poleceń służb. Sama cisza po alarmie to jeszcze nie odwołanie."},
  {k: "cwicz", p: "drill", n: "Alarm ćwiczebny", ile: "1 minuta", q: "Równy ton, 1 minuta", a: "Ćwiczenia", br: "Jeden równy ton, taki jak przy odwołaniu, ale trzy razy krótszy.",
    zn: "Ćwiczenia lub trening służb.", zr: "Nic nie musisz robić."},
  {k: "krotki", p: "service", n: "Próba techniczna", ile: "kilka sekund", br: "Krótkie włączenie, które może się powtórzyć w ciągu dnia.",
    zn: "Serwis syreny. Tak było w Tarnowie 25 listopada 2026, przy wymianie akumulatorów.", zr: "Nic nie musisz robić. Sprawdź u góry tej strony, czy test był zapowiedziany."},
];
// How strong and high the sound is at x (0..1 of three minutes): the drawn wave and the played one come from the same line.
const level = (k, x) => { const t = x * 180, r = t % 70;  // the fire signal: 3 x 40 s with 30 s between
  return k === "mod" ? .28 + .72 * Math.abs(Math.sin(x * Math.PI * 6)) : k === "ciag" ? .72 : k === "cwicz" ? (t < 60 ? .72 : 0) : k === "krotki" ? (t < 6 ? .72 : 0) : r < 40 ? Math.sin(r / 40 * Math.PI) : 0; };
const wave = (k, w, h) => { const n = Math.round(w / 4), mid = h / 2;
  return `<svg class="fala" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" aria-hidden="true">${Array.from({length: n}, (_, i) => { const y = Math.max(1.2, level(k, i / n) * (mid - 2)); return `<rect x="${i * 4}" y="${(mid - y).toFixed(1)}" width="2.4" height="${(2 * y).toFixed(1)}" rx="1.2"/>`; }).join("")}</svg>`; };
// Three minutes in twelve seconds, quietly, made in the browser: a siren's pitch climbs and falls with its strength.
const PLAY = 12;
let playing = null;
function stop() { if (!playing) return; const {ctx, el, frame} = playing; playing = null; cancelAnimationFrame(frame); ctx.close().catch(() => {});
  el.classList.remove("on"); el.style.removeProperty("--p"); const b = el.querySelector(".dz-play"); b.setAttribute("aria-label", b.dataset.say); }
function voice(ctx, k) {
  const gain = ctx.createGain(), low = ctx.createBiquadFilter(), n = 480, at = ctx.currentTime + .05, len = k === "krotki" ? 1 : k === "cwicz" ? PLAY / 3 : PLAY;
  const lv = Float32Array.from({length: n}, (_, i) => k === "krotki" ? .72 : level(k, Math.min(i / n * len / PLAY, .9999)));
  low.type = "lowpass"; low.frequency.value = 1500;
  gain.gain.setValueAtTime(0, ctx.currentTime); gain.gain.setValueCurveAtTime(lv.map((v, i) => .11 * Math.min(1, v * 2.2) * Math.min(1, i / 14, (n - 1 - i) / 14)), at, len);
  for (const [type, by] of [["sawtooth", 1], ["triangle", 1.006]]) { const o = ctx.createOscillator(); o.type = type; o.frequency.setValueCurveAtTime(lv.map(v => (150 + 330 * v) * by), at, len); o.connect(low); o.start(at); o.stop(at + len); }
  low.connect(gain).connect(ctx.destination);
  return {at, len};
}
function play(el, k) {
  const mine = playing?.el === el; stop(); if (mine) return;
  const Ctx = window.AudioContext || window.webkitAudioContext; if (!Ctx) return;
  const ctx = new Ctx(), {at, len} = voice(ctx, k); ctx.resume().catch(() => {});
  const b = el.querySelector(".dz-play"), end = k === "krotki" ? 6 / 180 : len / PLAY; b.setAttribute("aria-label", "Zatrzymaj"); el.classList.add("on");
  playing = {ctx, el, frame: 0};
  const step = () => { if (playing?.el !== el) return; const x = (ctx.currentTime - at) / len; el.style.setProperty("--p", Math.max(0, x) * end * 100 + "%"); if (x >= 1) return stop(); playing.frame = requestAnimationFrame(step); };
  step();
}
addEventListener("pagehide", stop); document.addEventListener("visibilitychange", () => document.hidden && stop());
function sirens(it) {
  const {H, D, sec, longDate, testNow, godziny, GDZIE, tileOf, za} = window.InfoWidgets, t = testNow(), last = it.tests.find(x => x.d < todayKey());
  const DAY = ["niedziela", "poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota"], aug = (todayKey() > todayKey().slice(0, 4) + "-08-01" ? +todayKey().slice(0, 4) + 1 : todayKey().slice(0, 4)) + "-08-01";
  const now = t ? `<section class="sy-now"><div class="wtiles">${tileOf(t.d)}</div><div><small>Zapowiedziany test · ${za(t.d)}</small><h2>${H(godziny(t))}</h2><p>${DAY[D(t.d).getDay()]} · ${H(GDZIE[t.where] || "Tarnów")}${t.what ? `. ${H(t.what)}` : ""}</p></div></section>`
    : `<section class="sy-now">${PICS.quiet}<div><h2>Nie znamy zapowiedzi testu na dziś</h2><p>Słyszysz syrenę? Potraktuj ją poważnie i włącz lokalne radio lub telewizję.</p>${last ? `<small>Ostatni znany test: ${longDate(last.d)}</small>` : ""}</div></section>`;
  const pick = `<section class="wg wbx">${sec("hearing", "Jaki dźwięk słyszysz?")}<div class="sy-q">${SOUNDS.filter(s => s.q).map(s => `<a class="s-${s.k}" href="#s-${s.k}">${wave(s.k, 200, 44)}<span>${s.q}</span><b>${s.a}</b></a>`).join("")}</div></section>`;
  const cards = SOUNDS.map(s => `<article class="dzr s-${s.k}" id="s-${s.k}"><div class="dz-t">${PICS[s.p]}<div><h2>${s.n}</h2><span><span class="ms">timer</span>${s.ile}</span></div>
      <button type="button" class="dz-play" data-k="${s.k}" data-say="Posłuchaj: ${s.n}" aria-label="Posłuchaj: ${s.n}"><span class="ms">play_arrow</span><span class="ms">stop</span></button>
      <div class="dz-w">${wave(s.k, 600, 56)}<div aria-hidden="true"><span>0</span><span>1 min</span><span>2 min</span><span>3 min</span></div></div></div>
    <div class="dz-b"><p class="dz-z">${s.zn}</p><p class="dz-h"><span class="ms">hearing</span>${s.br}</p><p class="dz-d${s.act ? " act" : ""}"><span class="ms f">${s.act ? "notification_important" : "check_circle"}</span>${s.zr}</p></div></article>`).join("");
  const about = `<article class="dzr s-aug"><div class="dz-t">${PICS.clock}<div><h2>Godzina W</h2><span><span class="ms">timer</span>1 sierpnia, 17:00</span></div>
      <div class="dz-w dz-za"><b>${za(aug)}</b><div><span>${longDate(aug)}</span></div></div></div>
    <div class="dz-b"><p class="dz-z">Rocznica wybuchu Powstania Warszawskiego.</p><p class="dz-h"><span class="ms">hearing</span>Syreny włączają się co roku o tej samej porze.</p><p class="dz-d"><span class="ms f">check_circle</span>Nic nie musisz robić. To nie jest alarm.</p></div></article>
    <p class="sy-n">Ćwiczenia mogą też używać sygnału alarmu i odwołania, dlatego liczy się zapowiedź. Długości według <a href="https://api.sejm.gov.pl/eli/acts/DU/2025/645/text.pdf" target="_blank" rel="noopener">rozporządzenia MSWiA</a>. Odtwarzany dźwięk to cicha symulacja: 3 minuty w ${PLAY} sekund.</p>`;
  const todo = `<section class="wg wbx">${sec("checklist", "Gdy nie wiesz, co się dzieje")}<ol class="sy-do">${[["phone", "Przeczytaj Alert RCB", "Przychodzi SMS-em na telefon."], ["radio", "Włącz lokalne radio lub telewizję", "Zrób to, o co proszą służby."],
    ["sms", "Powiedz domownikom i bliskim", "Do tych poza domem wyślij SMS. Rozmowy przeciążają sieć."], ["no112", "Nie dzwoń na 112, żeby zapytać o syrenę", "Ten numer jest dla osób, które potrzebują pomocy."]].map(([p, a, b]) => `<li>${PICS[p]}<div><b>${a}</b><span>${b}</span></div></li>`).join("")}</ol></section>`;
  return {main: now + pick, side: todo, below: `<div class="dz">${cards}${about}</div>`};
}
// ---------- where to hide ----------
// The fire service's shelter points (informacje/schronienie.py): the nearest one of each kind to an address or to where one is.
// The map's library and the data are fetched when the section comes near; the address search is that of /wybory/ and its files.
/*__SPRING__*/
const SHELTER = [
  {ic: "schedule", n: "Całą dobę", s: "Wejdziesz o każdej porze."},
  {ic: "door_open", n: "W określonych godzinach", s: "Wykaz nie podaje, w jakich."},
  {ic: "handshake", n: "Na żądanie", s: "Zamknięte. W razie zagrożenia zarządca powinien otworzyć."}];
// the international sign of civil defence: a blue triangle on orange
const SIGN = `<svg viewBox="0 0 92 92" aria-hidden="true"><rect width="92" height="92" rx="20" fill="#fff"/><rect x="8" y="8" width="76" height="76" rx="13" fill="#f5821f"/><path d="M46 20 73 68H19z" fill="#1f4fa8"/></svg>`;
const shelterBox = () => `<section class="uk" id="gdzie-sie-ukryc"><header class="uk-t">${SIGN}<div><h2>Gdzie się ukryć?</h2><p>Najbliższe punkty schronienia w Tarnowie i powiecie. To zwykłe budynki lub ich części, na przykład garaże podziemne, w których w razie zagrożenia jest bezpieczniej niż na zewnątrz.</p></div></header>
  <div class="uk-b"><div class="uk-q"><div class="uk-f"><span class="ms">search</span><input id="ukQ" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="ukS" aria-autocomplete="list" placeholder="Twój adres" aria-label="Twój adres w Tarnowie lub powiecie"><button type="button" data-uk="clear" aria-label="Wyczyść" hidden><span class="ms">close</span></button><ul id="ukS" role="listbox" hidden></ul></div>
    <button type="button" class="uk-me" data-uk="here"><span class="ms">my_location</span>Użyj mojej lokalizacji</button></div>
  <p class="uk-h" role="status">Podaj adres, a pokażemy najbliższe miejsce każdego rodzaju.</p><ul class="uk-l"></ul><div class="uk-m"><div id="ukMap"></div></div><p class="uk-x"></p></div></section>`;
function shelters(box, D, H, longDate) {
  const $ = s => box.querySelector(s), phone = () => innerWidth <= 800, fold = s => s.toLowerCase().replace(/ł/g, "l").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const P = D.p.map(([la, lo, a, k], i) => ({i, la, lo, a, k})), inp = $("#ukQ"), ul = $("#ukS"), clear = $('[data-uk="clear"]');
  let me = null, sel = -1, map = null, pop = null, sug = [], cur = -1, turn = 0;
  const dist = p => Math.hypot((p.la - me.la) * 111320, (p.lo - me.lo) * 111320 * Math.cos(me.la * Math.PI / 180));
  const far = m => m < 950 ? Math.max(10, Math.round(m / 10) * 10) + " m" : (m / 1000).toFixed(1).replace(".", ",") + " km";
  const near = () => SHELTER.map((_, k) => { const l = P.filter(p => p.k === k); return me ? l.sort((a, b) => dist(a) - dist(b))[0] : l[0]; }).filter(Boolean);
  const go = p => `https://www.google.com/maps/dir/?api=1&destination=${p.la},${p.lo}${me ? `&origin=${me.la},${me.lo}` : ""}&travelmode=walking`;
  const places = n => n === 1 ? "miejsce" : n % 10 > 1 && n % 10 < 5 && (n % 100 < 12 || n % 100 > 14) ? "miejsca" : "miejsc";
  function draw() {
    $(".uk-l").innerHTML = near().map(p => { const s = SHELTER[p.k], n = P.filter(x => x.k === p.k).length;
      return `<li class="k${p.k}${p.i === sel ? " on" : ""}"${me ? ` data-i="${p.i}"` : ""}><div class="uk-kd"><span class="uk-d"><span class="ms">${s.ic}</span></span><div><h3>${s.n}</h3><small>${s.s}</small></div></div>${me
        ? `<button type="button" aria-label="Pokaż na mapie: ${H(p.a)}, ${far(dist(p))}"><b class="km">${far(dist(p))}</b><b>${H(p.a)}</b></button><a href="${go(p)}" target="_blank" rel="noopener" aria-label="Trasa pieszo: ${H(p.a)}"><span class="ms">directions_walk</span>Trasa</a>`
        : `<p class="km">${n}<small>${places(n)} w Tarnowie i powiecie</small></p>`}</li>`; }).join("");
    if (!map?.getSource("uk-me")) return;
    mark();
    map.getSource("uk-me").setData({type: "FeatureCollection", features: me ? [{type: "Feature", properties: {}, geometry: {type: "Point", coordinates: [me.lo, me.la]}}] : []});
  }
  function mark() { box.querySelectorAll(".uk-l li").forEach(l => l.classList.toggle("on", l.dataset.i === String(sel))); if (map?.getLayer("uk-s")) map.setFilter("uk-s", ["==", ["get", "i"], sel]); }
  const say = t => { $(".uk-h").textContent = t; };
  function fit() {
    if (!map) return;
    if (!me) return map.jumpTo({center: [20.972, 50.014], zoom: phone() ? 11.2 : 12.2});
    const b = new maplibregl.LngLatBounds([me.lo, me.la], [me.lo, me.la]); near().forEach(p => b.extend([p.lo, p.la]));
    map.fitBounds(b, {padding: phone() ? 46 : 80, maxZoom: 16.4, duration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 700});
  }
  function show(i, fly = true) {
    sel = i; mark(); if (!map) return;
    const p = P[i]; pop?.remove(); if (fly) map.easeTo({center: [p.lo, p.la], zoom: Math.max(map.getZoom(), 15.5)});
    pop = new maplibregl.Popup({closeButton: false, focusAfterOpen: false, offset: 14}).setLngLat([p.lo, p.la]).setHTML(`<b>${H(p.a)}</b><br>${SHELTER[p.k].n}<br><a href="${go(p)}" target="_blank" rel="noopener">Trasa pieszo</a>`).addTo(map);
  }
  const shut = () => { ul.hidden = true; inp.setAttribute("aria-expanded", "false"); };
  function set(x) { turn++; me = x; sel = -1; pop?.remove(); inp.value = x ? x.t : ""; clear.hidden = !x; shut(); say(x ? "Najbliżej: " + x.t : "Podaj adres, a pokażemy najbliższe miejsce każdego rodzaju."); draw(); fit(); }
  // the address: every place of the county at once, a municipality's house numbers once they are needed
  const adr = {}, wait = {}, load = g => wait[g] ||= fetch(`/wybory/adr/${g}.json`).then(r => r.json()).then(v => { adr[g] = v; }).catch(e => { delete wait[g]; throw e; });
  const ST = D.idx.map(([g, l, s]) => ({g, l, s, k: l + "|" + s, t: s ? (g === D.city ? s : `${l}, ${s}`) : l, w: fold(s || l).split(/[\s-]+/), o: fold(l + " " + D.gm[g]).split(/[\s-]+/)}));
  const nat = (a, b) => a.localeCompare(b, "pl", {numeric: true});
  async function find(q) {
    const m = fold(q).replace(/^(ul|al|os|pl)\.?\s+/, "").trim().split(/[\s,]+/).filter(Boolean); if (!m.length) return [];
    const hit = ws => ST.filter(x => ws.every(w => x.w.some(y => y.startsWith(w)) || x.o.some(y => y.startsWith(w))) && ws.some(w => x.w.some(y => y.startsWith(w))))
      .sort((a, b) => ws.filter(w => b.w.includes(w)).length - ws.filter(w => a.w.includes(w)).length || (b.g === D.city) - (a.g === D.city) || !!a.s - !!b.s || a.w.length - b.w.length || nat(a.t, b.t));
    const all = hit(m), num = m.at(-1); if (all.length) return all.slice(0, 7);
    if (!/^\d/.test(num) || m.length < 2) return [];
    const base = hit(m.slice(0, -1)).slice(0, 6); await Promise.all([...new Set(base.map(x => x.g))].map(load));
    const row = (x, n) => ({...x, n, t: x.t + " " + n}), got = base.flatMap(x => Object.keys(adr[x.g][x.k]).filter(n => fold(n).startsWith(num)).sort(nat).slice(0, 7).map(n => row(x, n)));
    if (got.length || !base.length) return got.sort((a, b) => (fold(b.n) === num) - (fold(a.n) === num)).slice(0, 7);
    const off = n => Math.abs(parseInt(n) - parseInt(num));  // a number the list lacks: the closest one there is
    return [{...row(base[0], Object.keys(adr[base[0].g][base[0].k]).sort((a, b) => off(a) - off(b))[0]), by: 1}];
  }
  async function suggest() {
    clear.hidden = !inp.value; const my = ++turn; let got, lost = false;
    try { got = await find(inp.value); } catch { got = []; lost = true; }
    if (my !== turn) return; sug = got; cur = -1;
    const none = lost ? "Nie udało się wczytać adresów. Spróbuj ponownie." : inp.value.trim().length > 2 ? "Nie ma takiego adresu w Tarnowie ani w powiecie." : "";
    ul.innerHTML = sug.map((x, i) => `<li role="option" data-s="${i}"><b>${H(x.t)}</b><small>${x.by ? "najbliższy znany numer" : x.g === D.city ? "Tarnów" : H(D.gm[x.g])}${x.n ? "" : ", dopisz numer"}</small></li>`).join("") || (none && `<li><small>${none}</small></li>`);
    ul.hidden = !ul.innerHTML; inp.setAttribute("aria-expanded", String(!ul.hidden));
  }
  function pick(x) {
    if (!x) return;
    if (!x.n) { inp.value = (x.g === D.city ? x.s || x.l : [x.l, x.s].filter(Boolean).join(", ")) + " "; load(x.g).catch(() => {}); inp.focus(); return suggest(); }
    const [, lo, la] = adr[x.g][x.k][x.n]; set({t: x.t, la, lo});
  }
  inp.addEventListener("input", suggest);
  inp.addEventListener("keydown", e => {
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && sug.length) { e.preventDefault(); cur = (cur + (e.key === "ArrowDown" ? 1 : -1) + sug.length) % sug.length; [...ul.children].forEach((l, i) => l.classList.toggle("on", i === cur)); }
    else if (e.key === "Enter") pick(sug[Math.max(cur, 0)]); else if (e.key === "Escape") shut(); });
  document.addEventListener("click", e => { if (!e.target.closest(".uk-f")) shut(); });
  box.addEventListener("click", e => {
    const t = e.target, s = t.closest("[data-s]"), i = t.closest("[data-i]"), b = t.closest("[data-uk]")?.dataset.uk;
    if (s) pick(sug[s.dataset.s]); else if (i) { show(+i.dataset.i); if (!t.closest("a") && map) box.querySelector(".uk-m").scrollIntoView({block: "nearest", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth"}); }  // the whole card; "Trasa" shows the place too and opens the way there
    else if (b === "clear") { set(null); inp.focus(); }
    else if (b === "here") { say("Sprawdzamy, gdzie jesteś…");
      const no = () => say("Nie znamy Twojej lokalizacji. Wpisz adres.");
      navigator.geolocation ? navigator.geolocation.getCurrentPosition(g => {
        const x = {t: "Twoja lokalizacja", la: g.coords.latitude, lo: g.coords.longitude}; me = x;
        if (Math.min(...P.map(dist)) < 20000) return set(x);
        set(null); say("Jesteś poza Tarnowem i powiatem, a nasza mapa pokazuje tylko te miejsca. Całą Polskę ma aplikacja Gdzie się ukryć, link jest pod mapą."); }, no, {timeout: 15000, maximumAge: 60000}) : no(); } });
  $(".uk-x").innerHTML = `Wykaz <a href="https://dane.gov.pl/pl/dataset/28058,punkty-schronienia-w-polsce" target="_blank" rel="noopener">Państwowej Straży Pożarnej</a>, stan na ${longDate(D.d)}. Nie mówi, które to wejście ani ile osób się zmieści. Odległości liczymy w linii prostej. Aplikacja <a href="https://gdziesieukryc.pl/" target="_blank" rel="noopener">Gdzie się ukryć</a> działa też bez internetu, jeśli pobierzesz ją wcześniej.`;
  draw();
  return () => {  // the map, once its library is here
    map = window.ukMap = new maplibregl.Map({container: "ukMap", style: pageTheme.style(), center: [20.972, 50.014], zoom: 12, attributionControl: {compact: true}, cooperativeGestures: phone(),
      locale: {"CooperativeGesturesHandler.MobileHelpText": "Przesuń mapę dwoma palcami", "CooperativeGesturesHandler.WindowsHelpText": "Przytrzymaj Ctrl i przewiń, aby przybliżyć mapę", "CooperativeGesturesHandler.MacHelpText": "Przytrzymaj ⌘ i przewiń, aby przybliżyć mapę"}});
    map.addControl(new maplibregl.NavigationControl({showCompass: false}), "bottom-right"); pageTheme.follow(map);
    map.on("style.load", () => {  // again after each change of the theme
      const dark = pageTheme.dark(), css = getComputedStyle(box), col = ["match", ["get", "k"], 0, css.getPropertyValue("--g").trim(), 1, css.getPropertyValue("--h").trim(), css.getPropertyValue("--p").trim()];
      for (const l of map.getStyle().layers) if (/^poi/.test(l.id)) map.setLayoutProperty(l.id, "visibility", "none");
      if (!dark) for (const [id, p] of Object.entries(SPRING)) if (map.getLayer(id)) for (const [k, v] of Object.entries(p)) map.setPaintProperty(id, k, v);
      map.addSource("uk", {type: "geojson", data: {type: "FeatureCollection", features: P.map(p => ({type: "Feature", properties: {i: p.i, k: p.k}, geometry: {type: "Point", coordinates: [p.lo, p.la]}}))}});
      map.addSource("uk-me", {type: "geojson", data: {type: "FeatureCollection", features: []}});
      map.addLayer({id: "uk-p", type: "circle", source: "uk", layout: {"circle-sort-key": ["-", 3, ["get", "k"]]}, paint: {"circle-color": col, "circle-radius": ["interpolate", ["linear"], ["zoom"], 11, 5, 15, 11], "circle-stroke-color": "#fff", "circle-stroke-width": 2}});
      map.addLayer({id: "uk-s", type: "circle", source: "uk", filter: ["==", ["get", "i"], sel], paint: {"circle-color": col, "circle-radius": 15, "circle-stroke-color": dark ? "#fff" : "#1c1b1a", "circle-stroke-width": 4}});
      map.addLayer({id: "uk-me", type: "circle", source: "uk-me", paint: {"circle-color": "#c63327", "circle-radius": 10, "circle-stroke-color": "#fff", "circle-stroke-width": 4}});
      draw();
    });
    map.once("load", fit);
    map.on("click", "uk-p", e => show(e.features[0].properties.i, false));
    map.on("mouseenter", "uk-p", () => { map.getCanvas().style.cursor = "pointer"; }); map.on("mouseleave", "uk-p", () => { map.getCanvas().style.cursor = ""; });
  };
}
function sheltersWhenNear(box) {
  const {H, longDate} = window.InfoWidgets, CDN = "https://cdnjs.cloudflare.com/ajax/libs/maplibre-gl/4.7.1/maplibre-gl.min.";
  const go = async () => {
    let D; try { D = await (await fetch(document.body.dataset.shelters)).json(); } catch { box.remove(); return; }
    const drawMap = shelters(box, D, H, longDate), js = Object.assign(document.createElement("script"), {src: CDN + "js", onload: drawMap, onerror: () => box.querySelector(".uk-m").remove()});
    document.head.append(Object.assign(document.createElement("link"), {rel: "stylesheet", href: CDN + "css"}), js);  // the cards work without the map
  };
  const eye = new IntersectionObserver(([e]) => { if (e.isIntersecting) { eye.disconnect(); go(); } }, {rootMargin: "900px 0px"}); eye.observe(box);
  if (location.hash === "#" + box.id) box.scrollIntoView();
}
addEventListener("DOMContentLoaded", async () => {
  const {H, cityPage, use, fitOs, nameplateFont} = window.InfoWidgets, box = document.getElementById("in"), id = document.body.dataset.open;
  document.fonts?.load('20px "Material Symbols Rounded"').finally(() => document.documentElement.classList.add("icons"));
  let d; try { d = use(await (await fetch(document.body.dataset.json)).json()); } catch { return; }  // the text stays
  const it = id === "syreny" ? d.syreny : d.budzety.find(e => e.id === id); if (!it) return;
  const p = cityPage(it); nameplateFont();
  if (id === "syreny") { const s = sirens(it); p.below = s.below + p.side + shelterBox(); p.main = s.main; p.side = s.side; }
  // the official page: under everything, above it only while one can vote there
  const link = `<a class="in-a${p.top ? " top" : ""}" href="${H(p.url)}" target="_blank" rel="noopener">${H(p.act)}<span class="ms">open_in_new</span></a>`;
  box.innerHTML = `<header class="in-hero"><div class="in-tx"><p class="in-k">${H(p.kick)}</p><h1>${H(p.h).replace("\n", "<br>")}</h1><p class="in-s">${H(p.sub)}</p></div>
      <img src="/kafle/${p.img}.png" width="640" height="300" alt=""></header>${p.top ? link : ""}<div class="in-o"><div class="in-g"><div>${p.main}</div><div>${p.side}</div></div>${p.below ? `<div class="in-b">${p.below}</div>` : ""}</div>${p.top ? "" : link}`;
  const art = box.querySelector(".in-hero img"), paint = () => { art.src = `/kafle/${p.img}${pageTheme.dark() ? "-dark" : ""}.png`; };
  paint(); pageTheme.changed(paint); fitOs(box);
  const uk = box.querySelector(".uk"); if (uk) sheltersWhenNear(uk);
  box.addEventListener("click", ev => { const b = ev.target.closest(".dz-play"); if (b) play(b.closest(".dzr"), b.dataset.k); });
  // phones: the large projects or the small ones, not one under the other (informacja.css)
  const tabs = [...box.querySelectorAll(".bo-t button")], cols = box.querySelectorAll(".bow>div");
  const pick = i => { tabs.forEach((b, n) => b.setAttribute("aria-pressed", String(n === i))); cols.forEach((c, n) => c.classList.toggle("off", tabs.length > 1 && n !== i)); };
  tabs.forEach((b, i) => { b.onclick = () => pick(i); }); pick(0);
});
