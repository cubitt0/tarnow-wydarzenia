// The site's name in the header on special days (design: design/napis-nawigacja, owner, 1.1.2027). Every other day it is the drawing in the page's own sheet
// (.nz-w: the city with "wydarzenia" across it); on a day from DAYS another name stands in its place until midnight in Poland, with the day's date and
// title in a label: when pointed at, on a phone when tapped. Nothing is fetched on an ordinary day. The names are in nazwy.js.
// ?dzien=2027-12-24 in the address shows the name of that day.
(() => {
  // filled in by the build (nazwa.py): the days of announced elections, the strip of colours for 21 March
  const VOTES = /*WYBORY*/[], COLOURS = /*KOLORY*/"";
  const MON = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia"];
  const SHORT = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];

  // ---- which name on which day; a day is a number of days, so no clock or time zone gets in ----
  const at = (y, m, d) => Date.UTC(y, m - 1, d) / 864e5, dow = n => (n + 4) % 7;  // 0: Sunday
  const nth = (y, m, w, n) => { const a = at(y, m, 1); return a + (w - dow(a) + 7) % 7 + 7 * (n - 1); };
  const last = (y, m, w) => { const a = at(y, m + 1, 1) - 1; return a - (dow(a) - w + 7) % 7; };
  function easter(y) {
    const a = y % 19, b = y / 100 | 0, c = y % 100, d = b >> 2, e = b % 4, g = (8 * b + 13) / 25 | 0, h = (19 * a + b - d - g + 15) % 30, i = c >> 2, k = c % 4,
      l = (32 + 2 * e + 2 * i - h - k) % 7, m = (a + 11 * h + 22 * l) / 451 | 0, q = h + l - 7 * m + 114;
    return at(y, q / 31 | 0, q % 31 + 1);
  }
  // Two on one day: the earlier row wins.
  const DAYS = [
    [easter, "pisanka", "Wielkanoc"],
    [[1, 1], "kartka", "Nowy Rok"],
    [y => last(y, 1, 0), "serce", "Finał WOŚP"],
    [y => easter(y) - 52, "paczek", "Tłusty czwartek"],
    [[2, 13], "radio", "Światowy Dzień Radia"],
    [[2, 14], "serce", "Walentynki"],
    [[3, 7], "pieczec", "Urodziny Tarnowa"],
    [[3, 21], "kolory", "Międzynarodowy Dzień Koloru"],
    [[3, 27], "teatr", "Międzynarodowy Dzień Teatru"],
    [[4, 15], "sztuka", "Światowy Dzień Sztuki"],
    [y => nth(y, 4, 6, 3), "cyrk", "Światowy Dzień Cyrku"],
    [[4, 23], "ksiazka", "Światowy Dzień Książki"],
    [[4, 29], "taniec", "Międzynarodowy Dzień Tańca"],
    [[4, 30], "jazz", "Międzynarodowy Dzień Jazzu"],
    [[5, 1], "praca", "Święto Pracy"],
    [[5, 2], "flaga", "Dzień Flagi"],
    [[5, 3], "flaga", "Święto Konstytucji 3 maja"],
    [[5, 26], "mama", "Dzień Matki"],
    [[5, 27], "ratusz", "Dzień Samorządu Terytorialnego"],
    [[6, 1], "plakaty", "Dzień Dziecka"],
    [[6, 21], "plyta", "Święto Muzyki"],
    [y => { const a = at(y, 6, 21); return a + (5 - dow(a) + 7) % 7; }, "slonce", "Początek wakacji"],  // the Friday after 20 June
    [[8, 12], "gwiazda", "Noc Perseidów"],
    [[8, 31], "kaseta", "Ostatni dzień wakacji"],
    [y => at(y, 1, 1) + 255, "piksele", "Dzień Programisty"],  // the 256th day of the year
    [[9, 27], "tablica", "Światowy Dzień Turystyki"],
    [y => nth(y, 10, 5, 1), "usmiech", "Światowy Dzień Uśmiechu"],
    [[10, 9], "poczta", "Światowy Dzień Poczty"],
    [[10, 14], "linijka", "Dzień Nauczyciela"],
    [y => last(y, 10, 0), "zegar", "Zmiana czasu"],
    [[11, 1], "znicz", "Wszystkich Świętych"],
    [[11, 11], "flaga", "Święto Niepodległości"],
    [[11, 29], "klub", "Andrzejki"],
    [[12, 6], "bilet", "Mikołajki"],
    [[12, 24], "bombka", "Wigilia"],
    [[12, 25], "bombka", "Boże Narodzenie"],
    [[12, 26], "bombka", "Boże Narodzenie"],
    [[12, 28], "kino", "Urodziny kina"],
    [[12, 31], "neon", "Sylwester"],
  ];
  // Good Friday, 14 June, 1 September: the everyday name stays, whatever else falls on them. National mourning: its days here, as [year, month, day].
  const QUIET = [y => easter(y) - 2, [6, 14], [9, 1]], MOURNING = [];
  const on = (r, y) => typeof r === "function" ? r(y) : at(y, r[0], r[1]);
  const num = k => at(+k.slice(0, 4), +k.slice(5, 7), +k.slice(8, 10));
  const quiet = k => QUIET.some(r => on(r, +k.slice(0, 4)) === num(k)) || MOURNING.some(d => at(...d) === num(k));
  /** "2027-03-21" → ["kolory", "Międzynarodowy Dzień Koloru"], null on an ordinary day. */
  function name(k) {
    if (VOTES.includes(k)) return ["glosowanie", "Dzień wyborów"];
    const r = !quiet(k) && DAYS.find(r => on(r[0], +k.slice(0, 4)) === num(k));
    return r ? [r[1], r[2]] : null;
  }
  if (typeof document === "undefined") { module.exports = {name, quiet}; return; }  // tests/test_nazwa_0101.py

  const root = document.documentElement, version = new URL(document.currentScript.src).search;
  const wide = matchMedia("(min-width:861px)"), night = matchMedia("(prefers-color-scheme:dark)");
  // the address as it was opened: the calendar tidies it before this runs
  const asked = /^\d{4}-\d\d-\d\d$/.exec(new URL(performance.getEntriesByType("navigation")[0]?.name || location.href).searchParams.get("dzien") || "")?.[0];
  const today = () => asked || new Intl.DateTimeFormat("en-CA", {timeZone: "Europe/Warsaw", year: "numeric", month: "2-digit", day: "2-digit"}).format(new Date());
  // the label; on computers with no room for the words (see .nz-w in the sheet) the everyday ticket stands alone, without one
  const CSS = `:host{--gold:#e09a00;--red:#c0271d;--blue:#2459c7;--green:#0a7d3b;--purple:#7a3fc0;--teal:#007a6e;--orange:#e5600a;--mix:multiply}
:host(.dk){--gold:#ffd23f;--red:#ff6a5c;--blue:#7aa7ff;--green:#4ccb7c;--purple:#c48cff;--teal:#3fcabb;--orange:#ff9a52;--mix:screen}
slot{display:none}
.bub{position:absolute;top:calc(100% + 11px);left:0;width:max-content;max-width:min(270px,80vw);white-space:normal;background:#fffdf8;color:#1c1b1a;border-radius:13px;padding:10px 14px 11px;box-shadow:0 0 0 1px #0002,0 8px 26px #0000004d;font:400 14px/1.35 "Roboto Flex",sans-serif;opacity:0;visibility:hidden;transform:translateY(-5px);transition:.16s;pointer-events:none}
.bub::before{content:"";position:absolute;left:24px;top:-6px;width:13px;height:13px;background:inherit;transform:rotate(45deg);border-radius:3px 0 0 0}
.bub i{display:block;font-size:13px;font-style:normal;color:#6b6158;margin-bottom:1px}.bub b{display:block;font-weight:850;font-size:15.5px}
:host(.show) .bub{opacity:1;visibility:visible;transform:none}
@media(min-width:1100px) and (max-width:1215px){slot{display:contents}.v,.bub{display:none}}
@media(prefers-reduced-motion:reduce){.bub{transition:none}}`;

  let drawn, turn = 0, base = null, map = false, now = null;
  const hosts = () => document.querySelectorAll(".nz-n");
  const load = () => drawn ||= new Promise((ok, no) => {
    const s = document.createElement("script"); s.src = "/nazwy.js" + version; s.onload = () => ok(window.NAZWY); s.onerror = () => { drawn = null; no(Error("nazwy.js")); }; document.head.append(s);
  });
  const fonts = (n, css) => new Promise(ok => {
    if (!n.f || document.querySelector(`link[data-nz="${n.f}"]`)) return ok();
    const l = document.createElement("link"); l.rel = "stylesheet"; l.dataset.nz = n.f; l.onerror = ok;
    l.onload = () => Promise.all([...css.matchAll(/font: ?(\d+) [\d.]+px[^;}]*?("[^"]+"|[A-Z]\w+)[;}]/g)].filter(m => n.f.includes(m[2].replaceAll('"', "").replaceAll(" ", "+"))).map(m => document.fonts.load(`${m[1]} 20px ${m[2]}`, n.t))).then(ok, ok);
    l.href = `https://fonts.googleapis.com/css2?family=${n.f}&text=${encodeURIComponent(n.t)}&display=block`; document.head.append(l);
  });
  // The bar on a computer wears the page's colours the other way round; on a phone it does not, nor does the phone's menu.
  function tone() {
    const s = getComputedStyle(root).getPropertyValue("--surface").trim().slice(1), dark = s.length === 6 && parseInt(s.slice(0, 2), 16) < 128;
    hosts().forEach(h => h.classList.toggle("dk", dark !== wide.matches));
    hosts().forEach(h => { const v = h.shadowRoot?.querySelector(".v"); if (v) v.className = "v " + (dark !== wide.matches ? "ink" : "pap"); });
  }
  const label = (h, text) => { const a = h.closest("a,.brand"); if (!a || h.closest(".mn")) return;
    text ? a.setAttribute("aria-description", text) : a.removeAttribute("aria-description");
    if (a.localName !== "a") text ? a.tabIndex = 0 : a.removeAttribute("tabindex"); };

  /** what: [key, title, the day's key or ""], null for the everyday name */
  async function put(what) {
    const mine = ++turn;
    if (!what) { hosts().forEach(h => { if (h.shadowRoot) h.shadowRoot.innerHTML = "<slot></slot>"; h.style.visibility = ""; label(h, ""); }); return; }
    const [key, title, day] = what, slow = setTimeout(() => hosts().forEach(h => h.style.visibility = ""), 1500);
    if (!map) hosts().forEach(h => h.style.visibility = "hidden");  // not the everyday name first, then another
    try {
      const all = await load(), n = all[key];
      await fonts(n, all.css);
      if (mine !== turn) return;
      const d = day ? +day.slice(8) : "", when = day ? `${d} ${MON[+day.slice(5, 7) - 1]}` : "";
      const html = n.h.replace("__D__", d).replace("__M__", day && SHORT[+day.slice(5, 7) - 1]).replace("__K__", COLOURS || ["purple", "green", "blue", "red", "gold"].map(c => `<i class="b${c}" style="flex:1"></i>`).join(""));
      hosts().forEach(h => {
        const tip = title && !h.closest(".mn") ? `<span class="bub"><i>${when}</i><b>${title}</b></span>` : "";
        (h.shadowRoot || h.attachShadow({mode: "open"})).innerHTML = `<style>${all.css}${CSS}</style><span class="v">${html}</span>${tip}<slot></slot>`;
        label(h, title ? `${when}, ${title}` : "");
      });
      tone();
    } catch { if (mine === turn) put(null); }  // no connection: the everyday name
    finally { clearTimeout(slow); if (mine === turn) hosts().forEach(h => h.style.visibility = ""); }
  }

  // 35°C or more in Tarnów today, by the forecast the event pages show too; asked for from May to September, at most every three hours
  async function heat(k) {
    if (k.slice(5, 7) < "05" || k.slice(5, 7) > "09" || asked || quiet(k)) return null;
    let c; try { c = JSON.parse(localStorage.getItem("twc:upal")); } catch {}
    if (c?.d !== k || Date.now() - c.at > 108e5) {
      try {
        const r = await (await fetch("https://api.open-meteo.com/v1/forecast?latitude=50.01&longitude=20.99&daily=temperature_2m_max&timezone=Europe%2FWarsaw&forecast_days=1")).json();
        c = {d: r.daily.time[0], t: r.daily.temperature_2m_max[0], at: Date.now()}; localStorage.setItem("twc:upal", JSON.stringify(c));
      } catch { c ||= null; }
    }
    return c?.d === k && c.t >= 35 ? ["slonce", `Upał ${Math.round(c.t)}°C`, k] : null;
  }
  const show = () => put(map ? ["pinezka", "", ""] : base);
  async function check() {
    const k = today();
    if (k === now) return;
    now = k; const n = name(k); base = n && [...n, k]; show();
    if (!n) { const h = await heat(k); if (h && now === k) { base = h; show(); } }
  }
  /** The map of events is open: the Ó is a pin. */
  window.NAZWA = {map(open) { if (map !== open) { map = open; show(); } }};

  check();
  setInterval(check, 60e3);  // midnight on a page left open
  document.addEventListener("visibilitychange", () => document.hidden || check());
  new MutationObserver(tone).observe(root, {attributes: true, attributeFilter: ["data-theme"]});
  wide.addEventListener("change", tone); night.addEventListener("change", tone);
  // The label: a mouse over the name; a tap shows it first (a second one follows the link); the keyboard too. By the pointer used, not by what the
  // device says of itself: a computer with a touch screen has both.
  const host = e => e.target.closest?.(".nz")?.querySelector(".nz-n"), tip = h => h?.shadowRoot?.querySelector(".bub");
  const close = () => hosts().forEach(h => h.classList.remove("show"));
  let touch = false;
  document.addEventListener("pointerdown", e => { touch = e.pointerType !== "mouse"; });
  document.addEventListener("pointerover", e => { if (e.pointerType === "mouse") { const h = host(e); if (!h) close(); else if (tip(h)) h.classList.add("show"); } });
  root.addEventListener("pointerleave", e => e.pointerType === "mouse" && close());
  document.addEventListener("click", e => { if (!touch) return; const h = host(e), was = h?.classList.contains("show"); close(); if (tip(h) && !was) { e.preventDefault(); h.classList.add("show"); } });
  document.addEventListener("focusin", e => { const h = host(e); if (tip(h) && e.target.matches(":focus-visible")) h.classList.add("show"); });
  document.addEventListener("focusout", close);
  document.addEventListener("keydown", e => e.key === "Escape" && close());
})();
