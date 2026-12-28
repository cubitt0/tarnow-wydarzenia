/* "Co robić?" – the planner (planer.py writes its pages; design: design/planer).
   A few questions, one at a time, at most five; at the end a few events from the calendar's data (window.CAL), no AI.
   Each question earns its place: it is asked only when its answers split what is left. The answers are the address,
   /co-robic/weekend/muzyka/za-darmo/ (any order), so a plan can be shared; the shared link pins its dates.
   On the calendar it opens from the navbar button (#plOpen) over the page; on /co-robic/ pages (and 404.html for any
   deeper address) it opens by itself and closing it goes to the calendar. Classes are pl-*, so the pages' own styles
   never reach it. */
(() => {
  if (window.Planer || !window.CAL) return;
  const DAY = 864e5;
  const DNI = ["niedziela", "poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota"];
  const DNI_K = ["nd", "pn", "wt", "śr", "cz", "pt", "sb"];
  const MIES = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia"];
  const MIES_K = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"];
  const prm = new URLSearchParams(location.search);
  let NOW = prm.get("now") ? new Date(prm.get("now")) : new Date();

  const sod = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const addD = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n, d.getHours(), d.getMinutes());
  const at = (d, h) => new Date(d.getFullYear(), d.getMonth(), d.getDate(), h);
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const dm = d => `${d.getDate()} ${MIES[d.getMonth()]}`;
  const hm = d => `${d.getHours()}:${String(d.getMinutes()).padStart(2, "0")}`;
  const slug = s => s.toLowerCase().replace(/ł/g, "l").normalize("NFKD").replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 48).replace(/-[^-]*$/, m => (m.length < 4 ? "" : m));
  // 1 propozycja, 2–4 propozycje, 5+ propozycji
  const plural = (n, one, few, many) => {
    const t = n % 10, h = n % 100;
    return n === 1 ? one : t >= 2 && t <= 4 && (h < 12 || h > 14) ? few : many;
  };
  const nProp = n => `${n} ${plural(n, "propozycja", "propozycje", "propozycji")}`;
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  /* ---------- the events, as the questions need them ---------- */
  const KIDS = /dla dzieci|dzieci[aę]?(ch|om)?\b|rodzin|maluch|przedszkol|bajk|mikołaj|familijn|kids|junior|najmłodszych/i;
  const ADULT = /18\+|dla dorosłych|tylko dla pełnoletnich/i;
  const KID_GROUPS = ["dzieci", "maluchy", "rodziny", "przedszkola"];
  // An age limit, adults only or the residents of a place lock nobody out: listed as usual, with their line.
  const opensToAll = g => g === "wiek" || g === "dorosli" || /^(mieszkancy|wyborcy)/.test(g);
  const amount = pb => { if (!pb) return null; if (pb[3] === 1) return 0; const m = /(\d+(?:[.,]\d+)?)/.exec(pb[0] || ""); return m ? +m[1].replace(",", ".") : null; };
  // A contest is entered, not gone to at a time: no plan has it.
  const EV = CAL.events.filter(e => !e.x && (e.c || [])[0] !== "konkursy").map(e => {
    const S = new Date(e.s), E = e.e ? new Date(e.e) : new Date(S.getTime() + 2 * 3600e3);
    const au = e.au || null, keys = au?.g || [];
    let acc = au?.a || null;
    if ((acc === "tylko" || acc === "zamkniete") && keys[0] && opensToAll(keys[0])) acc = "z-mysla";
    const adult = ADULT.test(e.t + " " + (e.d || "")) || e.c.includes("imprezy") || (keys.includes("dorosli") && au?.a === "tylko") || /^18/.test(au?.y || "");
    const g = [...new Set([...keys, ...(e.c.includes("dzieci") || KIDS.test(e.t) || keys.some(k => KID_GROUPS.includes(k)) ? ["dzieci"] : [])])];
    const only = (acc === "tylko" || acc === "zamkniete") && !!keys[0];
    const y = /\d+/.exec(au?.y || "");
    return { id: e.id, t: e.t, S, E, ad: e.ad, c: e.c.length ? e.c : ["inne"], f: e.pb && e.pb[3] === 1 ? 1 : 0, fs: e.pb && e.pb[3] === 1 && !e.fq ? 1 : 0, a: amount(e.pb), pl: e.pb ? e.pb[0] : null,
      tw: e.tw, km: e.km, town: e.town, geo: e.geo, v: e.v, pn: e.pn, img: e.img, u: e.u, L: e.long, g, adult, only, og: only ? keys[0] : null,
      y: y ? +y[0] : null, z: e.z || 0, d: (e.d || "").replace(/[*_#>]/g, "").slice(0, 240) };
  });
  const href = e => (e.u ? "/" + e.u : "/#e=" + encodeURIComponent(e.id));

  /* ---------- when ---------- */
  // Occasions: offered under "Kiedy?" from 10 days before until they are over, when something is on then (at most two).
  const easter = y => {  // Meeus/Jones/Butcher
    const a = y % 19, b = Math.floor(y / 100), c = y % 100, d = Math.floor(b / 4), e = b % 4, f = Math.floor((b + 8) / 25), g = Math.floor((b - f + 1) / 3),
      h = (19 * a + b - d - g + 15) % 30, i = Math.floor(c / 4), k = c % 4, l = (32 + 2 * e + 2 * i - h - k) % 7, m = Math.floor((a + 11 * h + 22 * l) / 451);
    return new Date(y, Math.floor((h + l - 7 * m + 114) / 31) - 1, ((h + l - 7 * m + 114) % 31) + 1);
  };
  const dd = (y, m, d, h = 0) => new Date(y, m - 1, d, h);
  // [key, label, icon, year → [from, to)]; the same list in planer.py (OCCASIONS) for the pages.
  const OCCASIONS = [
    ["nowy-rok", "Nowy Rok", "celebration", y => [dd(y, 1, 1), dd(y, 1, 2)]],
    ["trzech-kroli", "Trzech Króli", "star", y => [dd(y, 1, 6), dd(y, 1, 7)]],
    ["dzien-babci", "Dzień Babci i Dziadka", "elderly", y => [dd(y, 1, 21), dd(y, 1, 23)]],
    ["walentynki", "Walentynki", "favorite", y => [dd(y, 2, 14), dd(y, 2, 15)]],
    ["dzien-kobiet", "Dzień Kobiet", "local_florist", y => [dd(y, 3, 8), dd(y, 3, 9)]],
    ["wielkanoc", "Wielkanoc", "egg", y => { const e = easter(y); return [addD(e, -1), addD(e, 2)]; }],
    ["majowka", "Majówka", "park", y => [dd(y, 5, 1), dd(y, 5, 4)]],
    ["dzien-matki", "Dzień Matki", "local_florist", y => [dd(y, 5, 26), dd(y, 5, 27)]],
    ["dzien-dziecka", "Dzień Dziecka", "child_care", y => [dd(y, 6, 1), dd(y, 6, 2)]],
    ["boze-cialo", "Boże Ciało", "church", y => { const e = addD(easter(y), 60); return [e, addD(e, 4)]; }],  // Thursday to Sunday
    ["noc-swietojanska", "Noc świętojańska", "local_fire_department", y => [dd(y, 6, 23, 16), dd(y, 6, 25)]],
    ["15-sierpnia", "15 sierpnia", "flag", y => [dd(y, 8, 15), dd(y, 8, 16)]],
    ["halloween", "Halloween", "nightlife", y => [dd(y, 10, 31, 16), dd(y, 11, 1, 6)]],
    ["wszystkich-swietych", "Wszystkich Świętych", "church", y => [dd(y, 11, 1), dd(y, 11, 3)]],
    ["11-listopada", "Święto Niepodległości", "flag", y => [dd(y, 11, 11), dd(y, 11, 12)]],
    ["andrzejki", "Andrzejki", "nightlife", y => [dd(y, 11, 29, 16), dd(y, 11, 30, 6)]],
    ["mikolajki", "Mikołajki", "redeem", y => [dd(y, 12, 6), dd(y, 12, 7)]],
    ["swieta", "W święta", "redeem", y => [dd(y, 12, 24), dd(y, 12, 27)]],
    ["sylwester", "Sylwester", "celebration", y => [dd(y, 12, 31, 16), dd(y + 1, 1, 1, 6)]],
  ];
  // Occasions without a fixed date, found in the events' titles (≥ 3 within 14 days): only those events.
  const TITLED = [
    ["ferie", "Ferie zimowe", "ac_unit", /\bferi(e|i|ach)\b/i],
    ["noc-muzeow", "Noc Muzeów", "museum", /noc(y)? muzeów/i],
    ["dni-tarnowa", "Dni Tarnowa", "festival", /dni tarnowa/i],
    ["wakacje", "Wakacje", "beach_access", /wakacj|lato w mieście|półkolon/i],
  ];
  const span = (A, B) => { const last = addD(sod(B), B.getHours() > 6 ? 0 : -1);  // to 6:00 = the night before
    return sod(A) - last === 0 ? dm(A) : A.getMonth() === last.getMonth() ? `${A.getDate()}–${dm(last)}` : `${dm(A)} – ${dm(last)}`; };
  function occasions(now = NOW) {
    const out = [];
    for (const [v, label, icon, f] of OCCASIONS) {
      for (const y of [now.getFullYear() - 1, now.getFullYear(), now.getFullYear() + 1]) {
        const [A, B] = f(y);
        if (B > now && A - now < 10 * DAY) out.push({ v, label, icon, sub: span(A, B), A: new Date(Math.max(A, now)), B, special: true, from: A });
      }
    }
    for (const [v, label, icon, re] of TITLED) {
      const es = EV.filter(e => re.test(e.t) && e.E > now && e.S - now < 14 * DAY);
      if (es.length >= 3) {
        const A = new Date(Math.max(now, Math.min(...es.map(e => e.S)))), B = new Date(Math.max(...es.map(e => e.E)));
        out.push({ v, label, icon, sub: span(A, B), A, B, special: true, titled: re, from: A });
      }
    }
    return out.sort((a, b) => a.from - b.from).slice(0, 2);
  }
  function windows(now = NOW) {
    const t0 = sod(now), dow = now.getDay(), W = [];
    W.push({ v: "dzis", label: now.getHours() >= 16 ? "Dziś wieczorem" : "Dziś", sub: `${DNI[dow]}, ${dm(now)}`, A: now, B: addD(t0, 1), icon: "today", day: true });
    const tom = addD(t0, 1);
    W.push({ v: "jutro", label: "Jutro", sub: `${DNI[tom.getDay()]}, ${dm(tom)}`, A: tom, B: addD(t0, 2), icon: "wb_sunny", day: true });
    if (dow === 6 || dow === 0) {
      W.push({ v: "weekend", label: "Jeszcze w ten weekend", sub: dow === 6 ? "dziś i jutro, do niedzieli" : "dziś, niedziela", A: now, B: addD(t0, dow === 6 ? 2 : 1), icon: "weekend" });
    } else {
      const sat = addD(t0, 6 - dow), fri = dow === 5;
      W.push({ v: "weekend", label: "W weekend", icon: "weekend",
        sub: fri ? `piątek wieczór – niedziela ${addD(sat, 1).getDate()} ${MIES_K[sat.getMonth()]}` : `sobota–niedziela, ${sat.getDate()}–${addD(sat, 1).getDate()} ${MIES_K[sat.getMonth()]}`,
        A: fri ? new Date(Math.max(now, at(t0, 17))) : sat, B: addD(sat, 2) });
    }
    W.push({ v: "tydzien", label: "W ciągu tygodnia", sub: `do ${DNI[addD(t0, 6).getDay()]}, ${dm(addD(t0, 6))}`, A: now, B: addD(t0, 7), icon: "date_range" });
    W.push(...occasions(now));
    W.push({ v: "dzien", label: "Inny dzień", sub: "wybierz z kalendarza", icon: "calendar_month", pick: true });
    return W;
  }
  function dayWindow(d) {
    const t = sod(d);
    return { v: iso(t), label: `${DNI[t.getDay()][0].toUpperCase()}${DNI[t.getDay()].slice(1)}, ${dm(t)}`, A: new Date(Math.max(t, NOW)), B: addD(t, 1), day: true };
  }
  const days = (n = 10) => Array.from({ length: n }, (_, i) => dayWindow(addD(sod(NOW), i)));
  const inWin = (e, w) => e.S < w.B && e.E > w.A && (!w.titled || w.titled.test(e.t));

  /* ---------- what ---------- */
  const kids = e => !e.adult && e.g.includes("dzieci");
  const familyOk = e => !e.adult && !e.only;
  const MOODS = [  // the same keys in planer.py (MOODS) for the pages
    { v: "muzyka", cat: "koncerty", label: "Posłuchać muzyki", icon: "music_note", w: "Muzyka" },
    { v: "scena", cat: "teatr", label: "Coś na scenie", sub: "teatr, kabaret, stand-up", icon: "theater_comedy", w: "Scena" },
    { v: "film", cat: "kino", label: "Film na dużym ekranie", icon: "movie", w: "Film" },
    { v: "sztuka", cat: "wystawy", label: "Pooglądać sztukę", sub: "wystawy i muzea", icon: "palette", w: "Sztuka" },
    { v: "jarmarki", cat: "festiwale", label: "Jarmark, festyn, plener", icon: "festival", w: "Jarmark" },
    { v: "ruch", cat: "sport", label: "Ruszyć się albo pokibicować", icon: "sports_soccer", w: "Sport" },
    { v: "wiedza", cat: "spotkania", label: "Posłuchać, pogadać, zwiedzić", sub: "wykłady, warsztaty, spacery", icon: "forum", w: "Wiedza" },
    { v: "klub", cat: "imprezy", label: "Potańczyć, wyjść do klubu", icon: "nightlife", w: "Klub" },
    { v: "za-miasto", cat: "wycieczki", label: "Wyrwać się za miasto", sub: "wycieczki i rajdy", icon: "hiking", w: "Za miasto" },
    { v: "kursy", cat: "kursy", label: "Nauczyć się czegoś", sub: "kursy i szkolenia", icon: "school", w: "Kursy" },
    { v: "dla-dzieci", cat: "dzieci", label: "Coś dla dzieci", sub: "spektakle, warsztaty, kino", icon: "child_care", w: "Dzieci" },
    { v: "uroczystosci", cat: "uroczystosci", label: "Uroczystości i msze", icon: "church", w: "Uroczystości" },
  ];
  const GENRES = [
    { v: "koledy", label: "Kolędy i świąteczne", icon: "redeem", re: /kolęd|świąteczn|pastorał|bożonarodzeniow|christmas|mikołaj/i },
    { v: "klasyka", label: "Klasyka, opera, organy", icon: "piano", re: /filharmon|symfon|kameraln|organ|recital|opera|operetk|kwartet|chór|orkiestr/i },
    { v: "jazz", label: "Jazz i blues", icon: "music_note", re: /jazz|blues|swing/i },
    { v: "rock", label: "Rock, metal, punk", icon: "electric_bolt", re: /rock|metal|punk|grunge/i },
    { v: "pop", label: "Pop, disco, do tańca", icon: "nightlife", re: /disco|\bpop\b|dance|\bdj\b|party|hip.?hop|rap\b/i },
    { v: "folk", label: "Folk i ludowa", icon: "forest", re: /folk|ludow|zespół pieśni|góral|kapela/i },
  ];
  const SPORT = [
    { v: "kibicowac", label: "Pokibicować", sub: "mecze i zawody", icon: "stadium", re: /mecz|liga|\bvs\.?\b| – |derby|play.?off|puchar|turniej/i },
    { v: "ruszac-sie", label: "Samemu się ruszyć", sub: "biegi, zajęcia, łyżwy", icon: "directions_run", re: /bieg|marsz|nordic|joga|yoga|rajd|ślizgawk|lodowisk|zajęcia|trening otwarty|zumba|rower/i },
  ];
  const filmName = e => e.t.replace(/\s*[-–(].*$/, "").replace(/\s+(2D|3D|dubbing|napisy|ATMOS).*$/i, "").trim();
  const filmKey = e => filmName(e).toLocaleLowerCase("pl");

  /* ---------- who: groups that some events are only for (audience.py's keys) ---------- */
  // [answer, label, icon, the groups it lets in]; groups by invitation are never offered (NEVER).
  const GRUPY = [
    ["senior", "Senior, 60+", "elderly", ["seniorzy"]],
    ["narzeczeni", "Para przed ślubem", "diamond", ["narzeczeni"]],
    ["kobieta", "Kobieta", "woman", ["kobiety"]],
    ["uczen", "Uczeń albo student", "school", ["mlodziez", "studenci"]],
    ["z-klasa", "Przychodzę z klasą lub grupą", "groups", ["szkoly", "przedszkola", "grupy-zorganizowane"]],
    ["branza", "Pracuję w branży", "work", ["specjalisci"]],
    ["czlonek", "Należę do klubu lub stowarzyszenia", "card_membership", ["czlonkowie"]],
    ["niepelnosprawnosc", "Osoba z niepełnosprawnością", "accessible", ["niepelnosprawni"]],
    ["krwiodawca", "Krwiodawca", "bloodtype", ["krwiodawcy"]],
    ["zawodnik", "Zawodnik albo drużyna", "sports", ["zawodnicy"]],
    ["wierni", "Wspólnota parafialna", "church", ["wierni", "duchowni"]],
  ];
  const NEVER = new Set(["radni", "zaproszeni", "laureaci", "podopieczni", "uczestnicy-programu"]);
  const GENITIVE = { seniorzy: "seniorów", narzeczeni: "narzeczonych", kobiety: "kobiet", mlodziez: "młodzieży", studenci: "studentów", szkoly: "szkół",
    przedszkola: "przedszkoli", "grupy-zorganizowane": "grup zorganizowanych", specjalisci: "specjalistów", czlonkowie: "członków",
    niepelnosprawni: "osób z niepełnosprawnością", krwiodawcy: "krwiodawców", zawodnicy: "zawodników", wierni: "wiernych", duchowni: "duchownych" };

  /* ---------- the questions ----------
     opts(R, A) → [{v, label, sub, icon, test}]; asked when at least two options keep something and one of them narrows the
     list. `when` gates a follow-up on an earlier answer; `extra`: only after the plan ("Mam jeszcze pytania"); `unlock`:
     its answers let group-only events in instead of filtering. */
  const Q = {
    kiedy: {
      kicker: "Kiedy", title: "Kiedy chcesz wyjść?", accent: "wystawy", shape: "sun", layout: "rows", always: true,
      opts: () => windows().map(w => ({ ...w, test: w.pick ? null : e => inWin(e, w) })),
    },
    co: {
      kicker: "Co", title: "Na co masz ochotę?", sub: "Możesz wybrać kilka.", accent: "koncerty", shape: "half", layout: "tiles", multi: true,
      opts(R) {
        const xmas = R.filter(e => e.c.includes("festiwale") && /jarmark|świąteczn|bożonarodzeniow|miasteczk|wigilia miejska/i.test(e.t)).length >= 2;
        return MOODS.map(m => ({ ...m, ...(m.v === "jarmarki" && xmas ? { label: "Jarmark świąteczny", sub: "i inne plenery", icon: "redeem" } : {}),
          test: e => e.c.includes(m.cat) }));
      },
      any: { v: "cokolwiek", label: "Zaskocz mnie", icon: "shuffle" },
    },
    film: {
      kicker: "Film", title: "Który film?", accent: "kino", shape: "square", layout: "posters", when: A => A.co?.includes("film"), scope: e => e.c.includes("kino"),
      opts(R) {
        const by = new Map();
        for (const e of R.filter(e => e.c.includes("kino"))) {
          const k = filmKey(e), nm = filmName(e);
          if (!by.has(k)) by.set(k, { k, name: nm, n: 0, img: e.img, places: new Set() });
          const f = by.get(k); f.n++;
          if (f.name === f.name.toUpperCase() && nm !== nm.toUpperCase()) f.name = nm;
          f.places.add(e.pn || e.town); if (!f.img) f.img = e.img;
        }
        return [...by.values()].sort((a, b) => b.n - a.n).map(f => ({
          v: slug(f.k), label: f.name, img: f.img, sub: `${f.n} ${plural(f.n, "seans", "seanse", "seansów")} · ${[...f.places].slice(0, 2).join(", ")}`,
          test: e => !e.c.includes("kino") || filmKey(e) === f.k,
        }));
      },
      any: { v: "obojetnie", label: "Którykolwiek", icon: "movie" }, minOpts: 3, countRaw: true,
    },
    muzyka: {
      kicker: "Muzyka", title: "Jakiej muzyki?", accent: "koncerty", shape: "half", layout: "tiles", multi: true, when: A => A.co?.includes("muzyka"), scope: e => e.c.includes("koncerty"),
      opts: () => GENRES.map(g => ({ ...g, test: e => !e.c.includes("koncerty") || g.re.test(e.t + " " + e.d) })),
      any: { v: "obojetnie", label: "Każdej", icon: "queue_music" },
    },
    ruch: {
      kicker: "Sport", title: "Kibicować czy się ruszać?", accent: "sport", shape: "circle", layout: "rows", when: A => A.co?.includes("ruch"), scope: e => e.c.includes("sport"),
      opts: () => SPORT.map(s => ({ ...s, test: e => !e.c.includes("sport") || s.re.test(e.t + " " + e.d) })),
      any: { v: "obojetnie", label: "Jedno i drugie", icon: "sports" },
    },
    zkim: {
      kicker: "Z kim", title: "Z kim idziesz?", accent: "dzieci", shape: "quarter", layout: "rows",
      when: A => !(A.co || "").includes("dla-dzieci"),  // "Coś dla dzieci" already said it
      opts: () => [
        { v: "solo", short: "Solo", label: "Sam albo sama", icon: "person", test: e => !kids(e) || e.c.length > 1 },
        { v: "we-dwoje", label: "We dwoje", icon: "favorite", test: e => !(e.c.length === 1 && e.c[0] === "dzieci") },
        { v: "z-dziecmi", label: "Z dziećmi", icon: "family_restroom", test: e => kids(e) || (familyOk(e) && ["wystawy", "festiwale"].some(c => e.c.includes(c))) },
        { v: "ze-znajomymi", label: "Ze znajomymi", icon: "groups", test: e => !(e.c.length === 1 && e.c[0] === "dzieci") },
        { v: "z-seniorami", short: "Z dziadkami", label: "Z rodzicami albo dziadkami", icon: "elderly", test: e => familyOk(e) && !e.c.includes("imprezy") },
      ],
      useful: (o, R) => { const k = o.find(x => x.v === "z-dziecmi").n; return k > 0 && k < R.length; },
    },
    wiek: {
      kicker: "Wiek dzieci", title: "Ile lat ma najmłodsze?", accent: "dzieci", shape: "quarter", layout: "tiles", when: A => A.zkim === "z-dziecmi" || (A.co || "").includes("dla-dzieci"),
      opts: () => [["0-3", "Do 3 lat", "stroller", 3], ["3-6", "3–6 lat", "toys", 6], ["7-12", "7–12 lat", "backpack", 12], ["13", "Nastolatek", "skateboarding", 18]]
        .map(([v, label, icon, max]) => ({ v: "dzieci-" + v, label, icon, test: e => e.y == null || e.y <= max })),
      any: { v: "obojetnie", label: "Różnie", icon: "diversity_1" },
    },
    grupa: {
      kicker: "Grupa", title: "Czy któraś z tych grup to ty?", sub: "Część wydarzeń jest tylko dla nich.", accent: "spotkania", shape: "circle",
      layout: "rows", multi: true, unlock: true,
      base: answers => applyAll(answers).filter(e => e.only && !NEVER.has(e.og)),
      opts: () => GRUPY.map(([v, label, icon, groups]) => ({ v, label, icon, groups, test: e => groups.includes(e.og) })),
      any: { v: "zadna", label: "Żadna z nich", icon: "do_not_disturb_on" },
    },
    gdzie: {
      kicker: "Gdzie", title: "Gdzie ci pasuje?", accent: "sport", shape: "circle", layout: "rows",
      opts: () => [
        { v: "tarnow", short: "Tarnów", label: "W Tarnowie", icon: "location_city", test: e => e.tw },
        { v: "blisko", label: "Blisko mnie", sub: "użyje lokalizacji telefonu", icon: "my_location", gps: true, test: e => e.tw },
        { v: "okolice", short: "Do 50 km", label: "Mogę dojechać", sub: "do 50 km od Tarnowa", icon: "directions_car", test: () => true },
        { v: "miasto", label: "Wybiorę miejscowość", icon: "pin_drop", pickTown: true, test: null },
      ],
      useful: (o, R) => { const t = R.filter(e => e.tw).length; return t > 0 && t < R.length; },
    },
    cena: {
      kicker: "Cena", title: "Ile możesz wydać?", accent: "kino", shape: "square", layout: "rows",
      opts: () => [
        { v: "za-darmo", short: "Za darmo", label: "Nic, za darmo", icon: "redeem", test: e => e.f === 1 },
        { v: "do-30-zl", label: "Do 30 zł", icon: "payments", test: e => e.f === 1 || (e.a != null && e.a <= 30) },
        { v: "obojetnie", short: "Każda cena", label: "Nie liczę", icon: "all_inclusive", test: () => true },
      ],
      useful: (o, R) => { const f = o[0].n, c = o[1].n; return f + c > 0 && c < R.length; },
    },
    pora: {
      kicker: "Pora", title: "O której ci pasuje?", accent: "spotkania", shape: "sun", layout: "rows", extra: true,
      opts: () => [
        { v: "rano", short: "Rano", label: "Przed południem", icon: "wb_twilight", test: e => e.L || e.ad || e.S.getHours() < 12 },
        { v: "po-poludniu", label: "Po południu", sub: "12–17", icon: "wb_sunny", test: e => e.L || e.ad || (e.S.getHours() >= 12 && e.S.getHours() < 17) },
        { v: "wieczorem", label: "Wieczorem", sub: "od 17", icon: "bedtime", test: e => e.L || e.ad || e.S.getHours() >= 17 },
      ],
    },
    skala: {
      kicker: "Skala", title: "Duże wydarzenie czy kameralnie?", accent: "teatr", shape: "half", layout: "rows", extra: true,
      opts: () => [
        { v: "duze", short: "Duże", label: "Coś dużego", sub: "hala, festiwal, gwiazda", icon: "stadium", test: e => e.z >= 4 },
        { v: "kameralne", label: "Kameralnie", sub: "klub, biblioteka, galeria", icon: "chair", test: e => e.z < 3 },
        { v: "obojetnie", label: "Wszystko jedno", icon: "all_inclusive", test: () => true },
      ],
    },
  };
  const ORDER = ["kiedy", "co", "film", "muzyka", "ruch", "zkim", "wiek", "grupa", "gdzie", "cena"];
  const EXTRA = ["grupa", "pora", "cena", "gdzie", "zkim", "skala"];
  const MAX = 5;

  /* ---------- applying answers ----------
     answers: [{q, v, short, icon, test, inc?, opt?}] in order. Events only for one group are left out unless
     "Czy któraś z tych grup to ty?" let them in (inc); groups by invitation never. */
  function apply(answers) {
    const inc = new Set(answers.flatMap(a => a.inc || []));
    let R = EV.filter(e => e.E > NOW && (!e.only || (inc.has(e.og) && !NEVER.has(e.og))));
    for (const a of answers) if (a.test) R = R.filter(a.test);
    return R;
  }
  function applyAll(answers) {  // with the group-only events kept: what "Grupa" counts from
    let R = EV.filter(e => e.E > NOW && !NEVER.has(e.og));
    for (const a of answers) if (a.test) R = R.filter(a.test);
    return R;
  }
  const thingKey = e => (e.c.includes("kino") ? "k:" + filmKey(e) : e.t.toLowerCase().slice(0, 40));
  const things = R => new Set(R.map(thingKey)).size;
  const answerMap = answers => Object.fromEntries(answers.map(a => [a.q, a.v]));

  function optionsFor(key, R, answers) {
    const q = Q[key], S = q.base ? q.base(answers) : q.scope ? R.filter(q.scope) : R;
    return q.opts(R, answerMap(answers)).map(o => {
      const sub = o.test ? S.filter(o.test) : S;
      return { ...o, n: q.countRaw ? sub.length : things(sub), raw: sub.length };
    });
  }
  function isUseful(key, o, R) {
    const q = Q[key];
    if (q.always) return true;
    if (q.useful) return q.useful(o, R);
    if (q.unlock) return o.some(x => x.n > 0);
    // an answer has to leave out a real share (10 %, at least 2) or the question changes nothing (ages: 37, 37, 37, 38)
    const real = o.filter(x => x.test && x.n > 0), S = q.scope ? R.filter(q.scope) : R, total = q.countRaw ? S.length : things(S);
    return real.length >= (q.minOpts || 2) && real.some(x => total - x.n >= Math.max(2, Math.ceil(total * 0.1)));
  }
  // The next question worth asking, or null: show the plan.
  function next(answers) {
    const R = apply(answers), A = answerMap(answers), asked = new Set(answers.map(a => a.q));
    if (asked.size >= MAX || (asked.size && things(R) <= 4)) return { q: null, R };
    for (const key of ORDER) {
      if (asked.has(key) || (Q[key].when && !Q[key].when(A))) continue;
      const o = optionsFor(key, R, answers);
      if (isUseful(key, o, R)) return { q: key, o, R };
    }
    return { q: null, R };
  }
  // "Mam jeszcze pytania": the questions that would still narrow the plan.
  function extras(answers) {
    const R = apply(answers), A = answerMap(answers), asked = new Set(answers.map(a => a.q));
    return [...EXTRA, ...ORDER].filter((k, i, all) => all.indexOf(k) === i && !asked.has(k) && !(Q[k].when && !Q[k].when(A)))
      .filter(k => isUseful(k, optionsFor(k, R, answers), R));
  }

  /* ---------- the plan ---------- */
  function rank(answers) {
    const R = apply(answers), A = answerMap(answers);
    const moods = (A.co || "").split("+").map(v => MOODS.find(m => m.v === v)?.cat).filter(Boolean);
    const longWanted = moods.includes("wystawy");
    const score = e => {
      let s = 0;
      if (moods.some(c => e.c.includes(c))) s += 3;
      if (A.zkim === "z-dziecmi" && kids(e)) s += 3;
      if (A.zkim === "we-dwoje" && (e.c.includes("koncerty") || e.c.includes("teatr"))) s += 1.5;
      if (A.zkim === "ze-znajomymi" && ["koncerty", "imprezy", "sport"].some(c => e.c.includes(c))) s += 1.5;
      if (A.zkim === "z-seniorami" && e.g.includes("seniorzy")) s += 2;
      if (e.only) s += 2;  // let in on purpose
      s += Math.min(e.z, 8) * 0.45;
      if (e.v) s += 0.8;
      if (e.img) s += 0.6;
      if (e.tw) s += 0.6;
      if (e.L && !longWanted) s -= 2.5;
      if (e.c.includes("kino")) s -= 1.2;  // a film plays all week; one screening is no event of the day
      if (e.km) s -= e.km / 25;
      return s;
    };
    const sorted = R.map(e => ({ e, s: score(e) })).sort((a, b) => b.s - a.s || a.e.S - b.e.S);
    const seen = new Set(), perCat = {}, picks = [], rest = [];
    const capCat = moods.length === 1 ? 9 : 2;
    for (const { e } of sorted) {
      const k = thingKey(e);
      if (seen.has(k)) continue;
      seen.add(k);
      const c = e.c[0];
      if (picks.length < 5 && (perCat[c] || 0) < capCat) { picks.push(e); perCat[c] = (perCat[c] || 0) + 1; } else rest.push(e);
    }
    const byTime = (a, b) => a.S - b.S;
    return { picks: picks.slice(0, 1).concat(picks.slice(1).sort(byTime)), rest: rest.sort(byTime), total: things(R), R };
  }
  // A plan with nothing in it: what dropping each answer would bring back.
  const loosen = answers => answers.map((a, i) => ({ a, i, n: things(apply(answers.filter((_, j) => j !== i))) })).filter(x => x.i > 0 && x.n > 0);

  /* ---------- the address ----------
     /co-robic/<when>/<what>/<who>/… – every part is unique across the questions, so any order reads.
     pinned (the shared link): "weekend" → weekend-2026-12-19, "dzis" → 2026-12-18, so it means the same days later. */
  function path(answers, pinned = false) {
    const parts = answers.map(a => {
      if (a.q === "kiedy" && pinned && a.opt) {
        const w = a.opt;
        if (w.day && w.v !== iso(sod(w.A))) return iso(sod(w.A));
        if (w.v === "weekend") return "weekend-" + iso(sod(w.A.getDay() === 5 ? addD(w.A, 1) : w.A));
        if (w.v === "tydzien") return "tydzien-" + iso(sod(w.A));
        if (w.special) return w.v + "-" + w.from.getFullYear();
      }
      return a.v;  // "blisko-5-km": never the coordinates
    }).filter(v => v && v !== "obojetnie" && v !== "cokolwiek" && v !== "zadna");
    return "/co-robic/" + parts.map(p => p + "/").join("");
  }
  function headline(answers) {
    const w = answers.find(a => a.q === "kiedy")?.opt;
    if (!w) return { big: "Co robić?", small: "" };
    const big = { dzis: w.label, jutro: "Jutro", weekend: "Twój weekend", tydzien: "Ten tydzień", swieta: "Święta" }[w.v] || w.label;
    const last = addD(sod(w.B), w.B.getHours() > 6 ? 0 : -1), first = sod(w.A);
    let small;
    if (w.v === "weekend") small = `${first.getDay() === 5 ? "piątek wieczór – niedziela" : first.getDay() === 0 ? "niedziela" : "sobota–niedziela"}, ${first.getDate() === last.getDate() ? "" : first.getDate() + "–"}${dm(last)}`;
    else if (w.day || w.v === "dzis" || w.v === "jutro") small = `${DNI[w.A.getDay()]}, ${dm(w.A)}`;
    else small = w.sub;
    return { big, small };
  }

  /* =====================================================================================================
     The screen
     ===================================================================================================== */
  const RM = matchMedia("(prefers-reduced-motion: reduce)").matches || prm.has("still");
  const EASE_MOVE = "cubic-bezier(.3,0,.2,1)";  // things that travel: seen leaving, seen arriving
  const EASE_DEC = "cubic-bezier(.05,.7,.1,1)", EASE_ACC = "cubic-bezier(.3,0,.8,.15)";
  const anim = (el, kf, o) => (RM ? el.animate(kf.map(f => ({ opacity: f.opacity ?? 1 })), { ...o, duration: Math.min(o.duration, 160), delay: 0 }) : el.animate(kf, o));
  const CAT_ICON = { koncerty: "music_note", teatr: "theater_comedy", kino: "movie", sport: "sports_soccer", wystawy: "palette", dzieci: "child_care", spotkania: "forum",
    imprezy: "nightlife", festiwale: "festival", uroczystosci: "church", wycieczki: "hiking", kursy: "school", inne: "event" };
  const CAT_SHORT = { koncerty: "Koncert", teatr: "Scena", kino: "Kino", sport: "Sport", wystawy: "Wystawa", dzieci: "Dla dzieci", spotkania: "Spotkanie", imprezy: "Impreza",
    festiwale: "Plener", uroczystosci: "Uroczystość", wycieczki: "Wycieczka", kursy: "Kurs", inne: "Inne" };
  const catVars = c => `--k:var(--k-${c});--ko:var(--ko-${c});--ka:var(--ka-${c});--koa:var(--koa-${c})`;
  const WD = d => DNI_K[d.getDay()];
  const LOGO = document.querySelector(".logo svg, .brand .logo svg")?.outerHTML || "";
  const SLUP = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.2v1.6"/><path d="M6.2 8.2c0-2.6 2.6-4.3 5.8-4.3s5.8 1.7 5.8 4.3z"/><path d="M7.6 8.2v12.6M16.4 8.2v12.6"/><path d="M5.4 21h13.2"/><rect x="10" y="11.2" width="4" height="5.2" rx=".6" stroke-width="1.7"/></svg>';
  const button = () => document.getElementById("plOpen");
  const standalone = () => !button();  // a /co-robic/ page or 404.html: closing goes to the calendar

  let pl, stage, foot, shape, trail, prog;
  let answers = [], steps = [], cur = -1, memo = {}, sel = new Set(), userPos = null, flying = null, homeURL = null, inerted = [];
  // The steps that have a browser history entry, oldest first (a plan opened from a link has one entry for all its
  // steps); going back inside the planner goes back through these, so the browser's back button stays in step.
  let hstack = [], pendingReplace = null;
  const said = a => !!(a.test || a.inc || a.q === "co");  // "wszystko jedno" says nothing

  function build() {
    if (pl) return;
    document.body.insertAdjacentHTML("beforeend", `
<div class="pl-root" id="planer" hidden role="dialog" aria-modal="true" aria-label="Co robić? Planer">
  <div class="pl-shape"></div>
  <div class="pl-top">
    <button class="pl-ib" data-pl="back" aria-label="Wstecz"><span class="ms">arrow_back</span></button>
    <div class="pl-prog" aria-hidden="true"></div>
    <button class="pl-ib" data-pl="close" aria-label="Zamknij"><span class="ms">close</span></button>
  </div>
  <nav class="pl-trail" aria-label="Twoje odpowiedzi"></nav>
  <div class="pl-stage"></div>
  <div class="pl-foot"></div>
</div>
<div class="pl-scrim" hidden></div>
<div class="pl-sheet" role="dialog" aria-modal="true" aria-label="Udostępnij plan" hidden></div>
<div class="pl-toast" role="status"></div>`);
    pl = document.getElementById("planer");
    [shape, stage, foot, trail, prog] = [".pl-shape", ".pl-stage", ".pl-foot", ".pl-trail", ".pl-prog"].map(s => pl.querySelector(s));
    pl.querySelector('[data-pl="back"]').onclick = () => back();
    pl.querySelector('[data-pl="close"]').onclick = () => close();
    addEventListener("resize", () => { if (!pl.hidden && steps[cur]) { setShape(steps[cur], true); fitAll(); } });
  }

  /* ---------- opening: the button's own shape grows to the whole screen (closing: back into it) ---------- */
  const fromButton = () => {
    const b = button(), r = b && b.offsetParent ? b.getBoundingClientRect() : null;
    return r ? `inset(${r.top}px ${innerWidth - r.right}px ${innerHeight - r.bottom}px ${r.left}px round ${r.height / 2}px)`
      : `inset(46% 42% 46% 42% round 40px)`;
  };
  function show_(push) {
    build();
    homeURL = homeURL || location.pathname + location.search + location.hash;
    pl.hidden = false;
    document.documentElement.classList.add("pl-on");
    // the page's loading state (planer.py LOADING_CSS) stays: what is under the planner never shows while it opens
    document.documentElement.style.overflow = "hidden";
    inerted = [...document.body.children].filter(el => !el.className.startsWith?.("pl-") && !el.inert);
    inerted.forEach(el => el.inert = true);
    anim(pl, [{ clipPath: fromButton() }, { clipPath: "inset(0px 0px 0px 0px round 0px)" }], { duration: 620, easing: EASE_MOVE });
  }
  function open() {
    if (pl && !pl.hidden) return;
    homeURL = location.pathname + location.search + location.hash;
    show_();
    answers = []; steps = []; cur = -1; sel = new Set();
    history.pushState({ pl: 0 }, "", "/co-robic/");
    hstack = [0];
    go(0, "fwd");
  }
  function close() {
    if (!pl || pl.hidden) return;
    const a = anim(pl, [{ clipPath: "inset(0px 0px 0px 0px round 0px)" }, { clipPath: fromButton() }], { duration: 380, easing: EASE_ACC });
    let done = false;
    const fin = () => {
      if (done) return; done = true;
      if (standalone()) { location.href = "/"; return; }
      pl.hidden = true; stage.innerHTML = "";
      delete shape.dataset.on; shape.removeAttribute("style");  // the next opening starts with its shape in place again
      document.documentElement.classList.remove("pl-on", "pl-boot");  // a /co-robic/ page: the calendar under it shows
      document.documentElement.style.overflow = "";
      inerted.forEach(el => el.inert = false); inerted = [];
      button()?.focus();
    };
    a.onfinish = fin; setTimeout(fin, 450);
    if (!standalone()) history.replaceState(null, "", homeURL || "/");
  }
  addEventListener("keydown", e => {
    if (!pl || pl.hidden) {
      if (e.key === "c" && !e.ctrlKey && !e.metaKey && !e.altKey && button() && !e.target.closest("input,textarea,[contenteditable]") && !document.querySelector("dialog[open]")) open();
      return;
    }
    e.stopImmediatePropagation();  // the page under it does not hear the keys
    if (!pl.parentNode.querySelector(".pl-sheet").hidden) { if (e.key === "Escape") closeShare(); return; }
    if (e.key === "Escape") close();
    else if (e.key === "Backspace" && !e.target.closest("input") || (e.altKey && e.key === "ArrowLeft")) { e.preventDefault(); back(); }
    else if (/^[1-9]$/.test(e.key)) stage.querySelectorAll(".pl-step:last-child .pl-opt")[+e.key - 1]?.click();
    else if (e.key === "Enter" && foot.querySelector(".pl-bt.pl-ink:not([disabled])") && document.activeElement?.tagName !== "BUTTON" && document.activeElement?.tagName !== "A") foot.querySelector(".pl-bt.pl-ink").click();
  }, true);
  addEventListener("popstate", ev => {
    const i = ev.state?.pl;
    if (pendingReplace != null) {  // the planner's own back: this entry now stands for that step
      const to = pendingReplace; pendingReplace = null;
      history.replaceState({ pl: to }, "", path(answers));
      return;
    }
    if (i == null) { if (pl && !pl.hidden) close(); else if (location.pathname.startsWith("/co-robic/")) fromPath(location.pathname); return; }
    if (!pl || pl.hidden || i > cur || !steps[i]) return fromPath(location.pathname);  // forward, or a plan left earlier
    if (i < cur) back(i, false);
  });

  /* ---------- moving between steps ---------- */
  function go(i, dir) {
    answers = answers.slice(0, i);
    const n = next(answers);
    steps = steps.slice(0, i);
    steps[i] = n.q ? { q: n.q, o: n.o, R: n.R } : { res: true };
    show(i, dir, true);
  }
  function back(to = cur - 1, push = true) {
    if (!pl.parentNode.querySelector(".pl-sheet").hidden) return closeShare();
    if (to < 0) return close();
    const s = steps[to];
    answers = answers.slice(0, to);
    if (s.q) { s.R = apply(answers); s.o = optionsFor(s.q, s.R, answers); }
    let n = 0;
    while (hstack.length > 1 && hstack.at(-1) > to) { hstack.pop(); n++; }
    if (push && n) { pendingReplace = hstack.at(-1) === to ? null : to; history.go(-n); }
    if (hstack.at(-1) !== to) { hstack[hstack.length - 1] = to; if (!push || !n) history.replaceState({ pl: to }, "", path(answers)); }
    show(to, "back", false);
  }
  function show(i, dir, push) {
    const old = stage.querySelector(".pl-step:not(.pl-leaving)");
    const prevCur = cur;
    cur = i;
    const s = steps[i];
    const el = s.res ? renderPlan() : renderQuestion(s, i);
    stage.appendChild(el);
    if (push && prevCur !== -1) { history.pushState({ pl: i }, "", path(answers)); hstack.push(i); }
    else if (push) { history.replaceState({ pl: i }, "", path(answers)); hstack = [i]; }
    const dx = dir === "back" ? -1 : 1;
    if (old) {
      old.classList.add("pl-leaving");
      anim(old, [{ opacity: 1, transform: "none" }, { opacity: 0, transform: `translateX(${-56 * dx}px)` }], { duration: 240, easing: EASE_ACC, fill: "forwards" }).onfinish = () => old.remove();
      setTimeout(() => old.isConnected && old.remove(), 400);
    }
    anim(el, [{ opacity: 0, transform: `translateX(${64 * dx}px)` }, { opacity: 1, transform: "none" }], { duration: 520, easing: EASE_DEC, delay: old ? 90 : 160, fill: "backwards" });
    el.querySelectorAll(".pl-qt .pl-w>span").forEach((w, k) => anim(w, [{ transform: "translateY(105%)" }, { transform: "none" }], { duration: 640, easing: EASE_DEC, delay: (old ? 140 : 260) + k * 55, fill: "backwards" }));
    el.querySelectorAll(".pl-opt,.pl-tk,.pl-more,.pl-rest,.pl-stp,.pl-allcal").forEach((o, k) =>
      anim(o, [{ opacity: 0, transform: o.classList.contains("pl-tk") ? `translateY(36px) rotate(${k % 2 ? 2.5 : -2.5}deg)` : "translateY(18px)" }, { opacity: 1, transform: "none" }],
        { duration: 520, easing: EASE_DEC, delay: (old ? 200 : 320) + Math.min(k, 10) * 45, fill: "backwards" }));
    fitTitle(el.querySelector(".pl-qt"));
    document.fonts?.ready.then(fitAll);  // measured again in the poster face once it is there
    setShape(s);
    drawProgress();
    drawTrail();
    drawFoot();
    setTimeout(() => el.querySelector(".pl-qt")?.focus({ preventScroll: true }), 50);
  }
  const words = t => t.split(" ").map(w => `<span class="pl-w"><span>${esc(w)}</span></span>`).join(" ");
  // A word never breaks, so the heading shrinks until its widest word fits the column ("NAJMŁODSZE?" on a wide screen).
  function fitTitle(h) {
    if (!h) return;
    h.style.fontSize = "";
    const room = h.clientWidth, widest = Math.max(...[...h.querySelectorAll(".pl-w")].map(w => w.getBoundingClientRect().width));
    if (room && widest > room) h.style.fontSize = Math.floor(parseFloat(getComputedStyle(h).fontSize) * room / widest * 0.97) + "px";
  }
  const fitAll = () => pl && !pl.hidden && pl.querySelectorAll(".pl-step:not(.pl-leaving) .pl-qt").forEach(fitTitle);

  /* ---------- the flat shape behind the poster: one per question, morphing between them ---------- */
  // instant: placed without its morph (the first screen, a resize: the phone's address bar showing or hiding).
  function setShape(s, instant = !shape.dataset.on) {
    const W = innerWidth, H = innerHeight, q = s.q ? Q[s.q] : null;
    const acc = q ? q.accent : (rank(answers).picks[0]?.c[0] || "inne");
    pl.style.setProperty("--acc-k", `var(--k-${acc})`); pl.style.setProperty("--acc-a", `var(--ka-${acc})`); pl.style.setProperty("--acc-oa", `var(--koa-${acc})`);
    const m = Math.min(W, 900);
    const [w, h, r, x, y, rot] = {
      sun: () => { const w = Math.min(m * .78, 560); return [w, w, "50%", W - w * .6, -w * .42, 0]; },
      half: () => { const w = Math.min(W * 1.05, 860); return [w, w / 2, `${w / 2}px ${w / 2}px 0 0`, (W - w) / 2 + W * .18, H - w / 2 * .62, 0]; },
      quarter: () => { const w = Math.min(m * .82, 600); return [w, w, `0 0 ${w}px 0`, -w * .18, -w * .3, 0]; },
      circle: () => { const w = Math.min(m * .66, 460); return [w, w, "50%", -w * .34, H - w * .66, 0]; },
      square: () => { const w = Math.min(m * .6, 420); return [w, w, "36px", W - w * .62, H - w * .7, 14]; },
      res: () => { const w = Math.min(m * .5, 340); return [w, w, "50%", W - w * .72, -w * .28, 0]; },
    }[q ? q.shape : "res"]();
    const place = `translate(${x}px,${y}px) rotate(${rot}deg)`;
    if (instant) shape.style.transition = "none";
    Object.assign(shape.style, { width: w + "px", height: h + "px", borderRadius: r, transform: place });
    if (instant) {
      shape.getBoundingClientRect();  // applied before the transitions come back
      shape.style.transition = "";
      // the first screen: it settles in where it belongs, instead of growing out of nothing across the screen
      if (!shape.dataset.on) anim(shape, [{ opacity: 0, transform: place + " scale(.86)" }, { opacity: 1, transform: place }], { duration: 700, easing: EASE_DEC, delay: 120, fill: "backwards" });
      shape.dataset.on = "1";
    }
  }

  /* ---------- progress: up to five, the unused fold away once the plan is ready ---------- */
  function drawProgress() {
    const asked = steps.filter(s => s.q && !Q[s.q].extra).length, res = steps[cur]?.res, isExtra = steps[cur]?.q && (Q[steps[cur].q].extra || steps[cur].fromPlan);
    let html = "";
    for (let k = 0; k < MAX; k++) {
      const cls = k < Math.min(cur, MAX) || (res && k < asked) ? "pl-done" : k === cur && !res ? "pl-now" : res ? "pl-gone" : "";
      html += `<i class="${cls}"></i>`;
    }
    prog.innerHTML = html + `<span>${res ? "Twój plan" : isExtra ? "Dodatkowe" : `${cur + 1} / ${MAX}`}</span>`;
  }

  /* ---------- the answers so far, as chips: tap one to change it ---------- */
  function drawTrail() {
    trail.style.visibility = steps[cur]?.res ? "hidden" : "";
    trail.innerHTML = answers.map((a, k) => !said(a)
      ? `<button class="pl-chip pl-skip" data-k="${k}" title="Pominięte: ${esc(Q[a.q].title)}">${esc(Q[a.q].kicker)}: –</button>`
      : `<button class="pl-chip${k === flying ? " pl-pending" : ""}" data-k="${k}"><span class="ms">${esc(a.icon || "check")}</span>${esc(a.short)}</button>`).join("");
    trail.querySelectorAll(".pl-chip").forEach(c => c.onclick = () => back(+c.dataset.k));
    trail.scrollLeft = trail.scrollWidth;
  }

  /* ---------- a question ---------- */
  function renderQuestion(s, i) {
    const q = Q[s.q], el = document.createElement("section");
    el.className = "pl-step"; el.dataset.q = s.q;
    sel = new Set(q.multi && memo[s.q] ? memo[s.q].split("+") : []);
    const o = s.o.filter(x => x.n > 0 || !x.test);
    const num = s.fromPlan || q.extra ? "+" : String(i + 1).padStart(2, "0");
    const on = x => (q.multi ? sel.has(x.v) : memo[s.q] === x.v) ? " pl-on" : "";
    const stamp = '<span class="pl-stamp"><span class="ms pl-ck">check</span><span class="ms pl-x">close</span></span>';
    const optHTML = x => {
      if (q.layout === "posters") return `<button class="pl-opt${on(x)}" data-v="${esc(x.v)}"><span class="pl-im" style="background-image:url('${esc(x.img || "")}')"></span>
        <span class="pl-tx"><b>${esc(x.label)}</b><small>${esc(x.sub || "")}</small></span>${stamp}</button>`;
      const n = x.test ? `<span class="pl-n">${x.n}<small>${s.q === "film" ? plural(x.n, "seans", "seanse", "seansów") : plural(x.n, "propozycja", "propozycje", "propozycji")}</small></span>`
        : `<span class="pl-n"><span class="ms">chevron_right</span></span>`;
      return `<button class="pl-opt${on(x)}" data-v="${esc(x.v)}" style="${x.cat ? catVars(x.cat) : ""}">
        <span class="pl-ic"><span class="ms f">${esc(x.icon || "check")}</span></span><span class="pl-tx"><b>${esc(x.label)}</b>${x.sub ? `<small>${esc(x.sub)}</small>` : ""}</span>${n}${stamp}</button>`;
    };
    const list = q.layout === "posters" ? o.slice(0, 8) : o;
    const any = q.any && !q.multi ? `<button class="pl-opt pl-any" data-v="${q.any.v}"><span class="pl-ic"><span class="ms f">${q.any.icon}</span></span><span class="pl-tx"><b>${esc(q.any.label)}</b></span></button>` : "";
    el.innerHTML = `<div class="pl-in"><div class="pl-poster">
        <div class="pl-kick"><b>${num}</b>${esc(s.fromPlan || q.extra ? "Dodatkowe pytanie" : q.kicker)}</div>
        <h2 class="pl-qt" tabindex="-1">${words(q.title)}</h2>${q.sub ? `<p class="pl-qs">${esc(q.sub)}</p>` : ""}
      </div><div><div class="pl-opts pl-${q.layout}${q.multi ? " pl-multi" : ""}">${list.map(optHTML).join("")}${any}</div></div></div>`;
    el.querySelectorAll(".pl-opt").forEach(b => {
      b.onpointerdown = () => b.classList.add("pl-press");
      b.onpointerup = b.onpointerleave = () => b.classList.remove("pl-press");
      b.onclick = () => choose(s, b);
    });
    return el;
  }
  function choose(s, b) {
    const q = Q[s.q], v = b.dataset.v;
    if (q.any && v === q.any.v) return answer(s, { v, short: q.any.label, icon: q.any.icon, test: null }, b);
    const x = s.o.find(o => o.v === v);
    if (x.pick) return pickDay(s, b);
    if (x.pickTown) return pickTown(s, b);
    if (x.gps) return pickNear(s, b);
    if (q.multi) {
      sel.has(v) ? sel.delete(v) : sel.add(v);
      b.classList.toggle("pl-on", sel.has(v));
      drawFoot();
      return;
    }
    stage.querySelectorAll(".pl-step:not(.pl-leaving) .pl-opt.pl-on").forEach(o => o !== b && o.classList.remove("pl-on"));
    b.classList.add("pl-on");
    answer(s, { v, short: x.short || x.label, icon: x.icon, test: x.test, opt: x }, b);
  }
  // The answer flies to its chip (measured first; the chip shows when it lands), then the next screen comes.
  function answer(s, a, from) {
    memo[s.q] = a.v;
    answers = answers.slice(0, cur);
    answers.push({ q: s.q, ...a });
    const toPlan = Q[s.q].extra || s.fromPlan || !next(answers).q;
    if (from && !RM && said(answers.at(-1))) {
      const k = answers.length - 1;
      flying = k;
      drawTrail();
      const chip = trail.querySelector(`.pl-chip[data-k="${k}"]`), c = chip.getBoundingClientRect(), r = from.getBoundingClientRect();
      const ghost = chip.cloneNode(true);
      ghost.classList.remove("pl-pending"); ghost.classList.add("pl-ghost");
      ghost.style.cssText = `left:${c.left}px;top:${c.top}px`;
      pl.appendChild(ghost);
      const sx = r.left + Math.min(16, r.width / 4) - c.left, sy = r.top + r.height / 2 - c.height / 2 - c.top;
      let landed = false;
      const land = () => { if (landed) return; landed = true; if (flying === k) flying = null; trail.querySelector(`.pl-chip[data-k="${k}"]`)?.classList.remove("pl-pending"); ghost.remove(); };
      ghost.animate([{ transform: `translate(${sx}px,${sy}px) scale(1.08)`, boxShadow: "3px 3px 0 var(--on-surface)" },
        { transform: "none", boxShadow: "0 0 0 var(--on-surface)", opacity: toPlan ? 0 : 1 }], { duration: 600, easing: EASE_MOVE, fill: "forwards" }).onfinish = land;
      setTimeout(land, 700);  // also when the animation's finish never comes (a background tab)
    }
    const kept = steps.slice(0, cur + 1);
    setTimeout(() => {
      steps = kept;
      if (Q[s.q].extra || s.fromPlan) { steps[cur + 1] = { res: true }; show(cur + 1, "fwd", true); }  // back to the plan
      else go(cur + 1, "fwd");
    }, from ? 300 : 0);
  }
  function multiDone(s) {
    const q = Q[s.q], os = s.o.filter(o => sel.has(o.v));
    const w = o => o.w || o.label.split(",")[0];
    const short = os.length === 1 ? os[0].label : os.length === 2 ? os.map(w).join(" + ") : `${w(os[0])} +${os.length - 1}`;
    const a = q.unlock ? { inc: os.flatMap(o => o.groups), test: null } : { test: e => os.some(o => o.test(e)) };
    answer(s, { v: os.map(o => o.v).join("+"), short, icon: os[0].icon, ...a }, foot.querySelector(".pl-ink"));
  }

  /* inline pickers grow under their option: a day, a town, a distance */
  function expandUnder(b, html) {
    b.closest(".pl-opts").querySelector(".pl-pick")?.remove();
    const p = document.createElement("div");
    p.className = "pl-pick"; p.innerHTML = `<div class="pl-pick-in">${html}</div>`;
    b.after(p);
    anim(p, [{ height: "0px", opacity: 0 }, { height: p.scrollHeight + "px", opacity: 1 }], { duration: 380, easing: EASE_DEC });
    setTimeout(() => p.scrollIntoView({ block: "nearest", behavior: RM ? "auto" : "smooth" }), 200);
    return p;
  }
  function pickDay(s, b) {
    const R = apply(answers.slice(0, cur));
    const ds = days(10).map(w => ({ w, n: things(R.filter(e => inWin(e, w))) }));
    const p = expandUnder(b, `<div class="pl-days">${ds.map(({ w, n }, k) =>
      `<button class="pl-day" data-k="${k}" ${n ? "" : "disabled"}><small>${DNI_K[w.A.getDay()]}</small><b>${w.A.getDate()}</b><i>${n}</i></button>`).join("")}</div>`);
    p.querySelectorAll(".pl-day").forEach(d => d.onclick = () => {
      const w = ds[+d.dataset.k].w;
      answer(s, { v: w.v, short: `${DNI_K[w.A.getDay()]} ${w.A.getDate()}.${w.A.getMonth() + 1}`, icon: "event", test: e => inWin(e, w), opt: w }, d);
    });
  }
  function pickTown(s, b) {
    const by = {};
    apply(answers.slice(0, cur)).forEach(e => { const t = e.tw ? "Tarnów" : e.town || ""; if (t) by[t] = (by[t] || 0) + 1; });
    const towns = Object.entries(by).sort((a, c) => (a[0] === "Tarnów" ? -1 : c[0] === "Tarnów" ? 1 : c[1] - a[1])).slice(0, 14);
    const p = expandUnder(b, towns.map(([t, n]) => `<button class="pl-pill" data-t="${esc(t)}">${esc(t)}<em>${n}</em></button>`).join(""));
    p.querySelectorAll(".pl-pill").forEach(x => x.onclick = () => {
      const t = x.dataset.t;
      answer(s, { v: t === "Tarnów" ? "tarnow" : slug(t), short: t, icon: "pin_drop", test: t === "Tarnów" ? e => e.tw : e => !e.tw && e.town === t }, x);
    });
  }
  const dist = (a, b) => { const R = 6371, r = Math.PI / 180, dl = (b[0] - a[0]) * r, dn = (b[1] - a[1]) * r;
    return 2 * R * Math.asin(Math.sqrt(Math.sin(dl / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dn / 2) ** 2)); };
  const RYNEK = [50.0125, 20.9883];
  function pickNear(s, b) {
    const p = expandUnder(b, `<span class="pl-gps"><span class="pl-spin"></span>Pytamy telefon o lokalizację. Zostaje na urządzeniu, nie trafia do adresu.</span>`);
    const radii = pos => {
      const R = apply(answers.slice(0, cur));
      const rs = [2, 5, 10, 25].map(km => ({ km, n: things(R.filter(e => e.geo && dist(pos.c, e.geo) <= km)) }));
      p.querySelector(".pl-pick-in").innerHTML = `<span class="pl-gps"><span class="ms">my_location</span>${esc(pos.label)}</span>` +
        rs.map(r => `<button class="pl-pill" data-km="${r.km}" ${r.n ? "" : "disabled"}>do ${r.km} km<em>${r.n}</em></button>`).join("");
      p.querySelectorAll(".pl-pill").forEach(x => x.onclick = () => {
        const km = +x.dataset.km;
        answer(s, { v: `blisko-${km}-km`, short: `Do ${km} km`, icon: "my_location", test: e => !!e.geo && dist(pos.c, e.geo) <= km }, x);
      });
      p.style.height = "auto";
    };
    const fallback = () => radii({ c: RYNEK, label: "Bez lokalizacji liczymy od Rynku." });
    if (userPos) return radii(userPos);
    if (!navigator.geolocation) return fallback();
    const t = setTimeout(fallback, 8000);
    navigator.geolocation.getCurrentPosition(g => { clearTimeout(t); userPos = { c: [g.coords.latitude, g.coords.longitude], label: "Liczymy od miejsca, w którym jesteś." }; radii(userPos); },
      () => { clearTimeout(t); fallback(); }, { timeout: 7500, maximumAge: 6e5 });
  }

  /* ---------- the bottom bar ---------- */
  let shownN = 0;
  function drawFoot() {
    const s = steps[cur];
    foot.className = "pl-foot" + (s.res ? " pl-res-foot" : "");
    if (s.res) {
      const r = rank(answers);
      foot.innerHTML = `<span class="pl-cnt"><b>${r.total}</b>${plural(r.total, "propozycja", "propozycje", "propozycji")}</span>
        <button class="pl-bt pl-txt" data-pl="again"><span class="ms">restart_alt</span>Od nowa</button><button class="pl-bt pl-ink" data-pl="share" ${r.total ? "" : "disabled"}><span class="ms">ios_share</span>Udostępnij</button>`;
      // a new entry: the browser's back button returns to this plan
      foot.querySelector('[data-pl="again"]').onclick = () => { memo = {}; answers = []; steps = []; go(0, "back"); };
      foot.querySelector('[data-pl="share"]').onclick = openShare;
      return ticker(r.total);
    }
    const q = Q[s.q];
    const n = q.multi && sel.size && !q.unlock ? things(s.R.filter(e => s.o.filter(o => sel.has(o.v)).some(o => o.test(e)))) : things(s.R);
    foot.innerHTML = `<span class="pl-cnt"><b>${n}</b>${q.multi && sel.size && !q.unlock ? "pasuje do wyboru" : plural(n, "propozycja", "propozycje", "propozycji")}</span>` +
      // nothing chosen yet: "Zaskocz mnie" is the button to press; once something is, "Dalej" takes over
      (q.multi ? `<button class="pl-bt ${sel.size ? "pl-alt" : "pl-ink"}" data-pl="skip"><span class="ms">${esc(q.any?.icon || "all_inclusive")}</span>${esc(q.any?.label || "Wszystko jedno")}</button>` +
        `<button class="pl-bt ${sel.size ? "pl-ink" : "pl-alt"}" data-pl="next" ${sel.size ? "" : "disabled"}>Dalej<span class="ms">arrow_forward</span></button>`
        : `<button class="pl-bt pl-txt" data-pl="skip">${s.q === "kiedy" ? "Najbliższe dni" : "Pomiń"}<span class="ms">fast_forward</span></button>`);
    ticker(n);
    foot.querySelector('[data-pl="skip"]').onclick = () => {
      if (s.q === "kiedy") { const w = s.o.find(o => o.v === "tydzien"); return answer(s, { v: w.v, short: w.label, icon: w.icon, test: w.test, opt: w }); }
      answer(s, { v: q.any?.v || "obojetnie", short: q.any?.label || "Wszystko jedno", icon: q.any?.icon || "all_inclusive", test: null });
    };
    if (q.multi) foot.querySelector('[data-pl="next"]').onclick = () => multiDone(s);
  }
  function ticker(n) {
    const b = foot.querySelector(".pl-cnt b");
    const from = shownN, t0 = performance.now(), d = 420;
    shownN = n;
    if (RM || from === n) { b.textContent = n; return; }
    const tick = t => { const k = Math.max(0, Math.min(1, (t - t0) / d)), e = 1 - Math.pow(1 - k, 3); b.textContent = Math.round(from + (n - from) * e); if (k < 1) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  }

  /* ---------- the plan ---------- */
  const winA = () => answers.find(a => a.q === "kiedy")?.opt?.A || NOW;
  // [small, big, line] of a ticket's stub: day and hour, or "trwa do" + the last day for what began before the chosen time
  const stubParts = e => (e.L || e.S < sod(winA())) ? ["trwa do", String(e.E.getDate()), MIES_K[e.E.getMonth()]]
    : [WD(e.S), String(e.S.getDate()), e.ad ? "cały dzień" : hm(e.S)];
  function ticket(e, hero) {
    const c = e.c[0], place = e.pn || e.town || "", price = e.fs ? "Wstęp wolny" : e.f ? "" : e.pl || "";
    const aud = e.only ? "Tylko dla " + (GENITIVE[e.og] || e.og) : e.g.includes("dzieci") && !e.adult ? "Dla dzieci" : e.g.includes("seniorzy") ? "Dla seniorów" : e.adult ? "18+" : "";
    const [sm, bg, ln] = stubParts(e);
    const stub = `<span class="pl-stub"><small>${sm}</small><b>${bg}</b><i>${esc(ln)}</i></span>`;
    const meta = `<span class="pl-meta"><span><span class="ms">location_on</span>${esc(place)}${!e.tw && e.km ? ` · ${e.km} km` : ""}</span>${price ? `<span><span class="ms">confirmation_number</span>${esc(price)}</span>` : ""}${aud ? `<span class="pl-aud">${esc(aud)}</span>` : ""}</span>`;
    const cat = `<span class="pl-cat"><span class="ms f">${CAT_ICON[c] || "event"}</span>${CAT_SHORT[c] || c}</span>`;
    if (hero) return `<li class="pl-hero"><a class="pl-tk" href="${href(e)}" style="${catVars(c)}">
        <span class="pl-im" style="${e.img ? `background-image:url('${esc(e.img)}')` : ""}">${e.img ? "" : `<span class="ms f">${CAT_ICON[c] || "event"}</span>`}<span class="pl-badge">Na start</span></span>
        <span class="pl-row">${stub}<span class="pl-bd">${cat}<b class="pl-h">${esc(e.t)}</b>${e.d ? `<span class="pl-lead">${esc(e.d)}</span>` : ""}${meta}</span></span></a></li>`;
    return `<li><a class="pl-tk" href="${href(e)}" style="${catVars(c)}">${stub}<span class="pl-bd">${cat}<b class="pl-h">${esc(e.t)}</b>${meta}</span></a></li>`;
  }
  function renderPlan() {
    const el = document.createElement("section");
    el.className = "pl-step pl-res";
    const r = rank(answers), h = headline(answers), w = answers.find(a => a.q === "kiedy")?.opt;
    const rots = [-2, 1.5, -1, 2, -1.5, 1];
    const stamps = answers.map((a, k) => {
      if (!said(a)) return "";
      const cat = a.q === "co" ? MOODS.find(m => m.v === a.v.split("+")[0])?.cat : null, fixed = a.q === "kiedy";
      return `<span class="pl-stp${fixed ? " pl-fix" : ""}" style="--r:${rots[k % 6]}deg;${cat ? catVars(cat) : ""}">${esc(a.short)}${fixed ? "" : `<button data-k="${k}" aria-label="Usuń: ${esc(a.short)}"><span class="ms">close</span></button>`}</span>`;
    }).join("");
    const ex = extras(answers).slice(0, 3);
    const byDay = {};
    r.rest.slice(0, 40).forEach(e => { const k = e.L || e.S < sod(winA()) ? "Trwa dłużej" : `${DNI[e.S.getDay()]}, ${dm(e.S)}`; (byDay[k] = byDay[k] || []).push(e); });
    const cal = w ? `/#dzien=${iso(sod(w.A))}${sod(w.A) - addD(sod(w.B), -1) ? "_" + iso(addD(sod(w.B), w.B.getHours() > 6 ? 0 : -1)) : ""}` : "/";
    el.innerHTML = `<div class="pl-in"><div class="pl-poster">
        <div class="pl-kick">Twój plan · ${r.total ? nProp(r.total) : "pusto"}</div>
        <h2 class="pl-qt" tabindex="-1">${words(h.big)}</h2>
        <p class="pl-when">${esc(h.small)}</p>
        <div class="pl-stamps">${stamps}</div>
      </div>
      ${r.total ? `<ol class="pl-picks">${r.picks.map((e, k) => ticket(e, k === 0)).join("")}</ol>` :
        `<div class="pl-empty"><p>Nic nie pasuje do wszystkich odpowiedzi naraz. Bez jednej z nich znajdzie się więcej:</p>${loosen(answers).map(x =>
          `<button class="pl-pill" data-drop="${x.i}">bez „${esc(x.a.short)}”<em>${x.n}</em></button>`).join("")}</div>`}
      ${ex.length ? `<div class="pl-more"><div><b>Mam jeszcze pytania</b><span>Zawęzić? Każde pytanie odpowiada na to, co zostało w planie.</span></div><span class="ms">quiz</span>
        <div class="pl-qs2">${ex.map(k => `<button class="pl-pill" data-ex="${k}">${esc(Q[k].title)}</button>`).join("")}</div></div>` : ""}
      ${r.rest.length ? `<details class="pl-rest"><summary>Pasują też · ${r.rest.length}<span class="ms">expand_more</span></summary>${Object.entries(byDay).map(([d, es]) =>
        `<h5>${esc(d)}</h5>${es.map(e => `<a class="pl-ri" href="${href(e)}" style="${catVars(e.c[0])}"><time>${e.L || e.ad || e.S < sod(winA()) ? "" : hm(e.S)}</time><i></i><span><b>${esc(e.t)}</b><small>${esc(e.pn || e.town || "")}${e.fs ? " · wstęp wolny" : ""}</small></span></a>`).join("")}`).join("")}</details>` : ""}
      <a class="pl-allcal pl-bt pl-alt" href="${cal}"><span class="ms">calendar_month</span>Wszystko z tych dni w kalendarzu</a>
    </div>`;
    el.querySelectorAll(".pl-stp button").forEach(b => b.onclick = () => dropAnswer(+b.dataset.k));
    el.querySelectorAll("[data-drop]").forEach(b => b.onclick = () => dropAnswer(+b.dataset.drop));
    el.querySelectorAll("[data-ex]").forEach(b => b.onclick = () => askExtra(b.dataset.ex));
    el.querySelector(".pl-allcal").onclick = ev => { if (!standalone()) { ev.preventDefault(); homeURL = cal; close(); setTimeout(() => { location.hash = cal.slice(2); }, 60); } };
    return el;
  }
  function dropAnswer(k) {
    answers.splice(k, 1);
    steps = [...steps.slice(0, k), ...steps.slice(k + 1)];
    cur = steps.length - 1;
    steps[cur] = { res: true };
    history.replaceState({ pl: cur }, "", path(answers));
    hstack = hstack.filter(i => i < cur).concat(cur);
    show(cur, "fwd", false);
  }
  function askExtra(key) {
    const R = apply(answers);
    steps = steps.slice(0, cur + 1);
    steps[cur] = { q: key, o: optionsFor(key, R, answers), R, fromPlan: true };  // answering it comes back to a new plan
    show(cur, "fwd", false);
  }

  /* ---------- share: the plan as a poster (Afisz 4:5) and its pinned link ---------- */
  // planer.py puts the light theme's tokens here: the poster is always the light paper, whatever the page's theme.
  const POSTER_TOKENS = "/*POSTER-TOKENS*/";
  const POSTER_CSS = `.pl-art{${POSTER_TOKENS};width:1080px;height:1350px;background:#faf8f5;color:#1c1b1a;font-family:"Roboto Flex",Roboto,system-ui,sans-serif;overflow:hidden;position:relative;padding:72px 80px 64px;display:flex;flex-direction:column;box-sizing:border-box}
.pl-art *{box-sizing:border-box}
.pl-art .pa-shape{position:absolute;border-radius:50%;width:760px;height:760px;right:-230px;top:-250px}
.pl-art .pa-brand{position:relative;display:flex;align-items:center;gap:18px;font-weight:800;font-size:30px;line-height:1;letter-spacing:.14em;text-transform:uppercase}
.pl-art .pa-brand .lg{width:64px;height:64px;border-radius:18px;background:#1c1b1a;color:#faf8f5;display:flex;align-items:center;justify-content:center}
.pl-art .pa-brand svg{width:80%;height:80%;fill:currentColor}
.pl-art h1{position:relative;margin:56px 0 0;font-weight:900;font-size:160px;line-height:1.04;font-stretch:28%;text-transform:uppercase}
.pl-art .pa-when{position:relative;font-weight:800;font-size:52px;line-height:1.1;font-stretch:70%;margin:22px 0 0}
.pl-art .pa-stamps{display:flex;flex-wrap:wrap;gap:16px;margin:34px 0 0}
.pl-art .pa-stamps span{border:4px solid #1c1b1a;border-radius:16px;padding:12px 20px;font-weight:800;font-size:30px;line-height:1;letter-spacing:.06em;text-transform:uppercase;transform:rotate(var(--r))}
.pl-art .pa-list{margin:44px 0 0;display:flex;flex-direction:column;gap:22px;flex:1;min-height:0;overflow:hidden;padding:0 12px 12px 0}
.pl-art .pa-it{display:flex;min-height:132px;border:4px solid #1c1b1a;border-radius:26px;background:#fff;box-shadow:10px 10px 0 #1c1b1a;flex:none}
.pl-art .pa-it .s{width:150px;flex:none;display:flex;flex-direction:column;align-items:center;justify-content:center;border-right:4px dashed #1c1b1a;padding:10px 0;border-radius:22px 0 0 22px}
.pl-art .pa-it .s small{font-weight:800;font-size:22px;line-height:1;letter-spacing:.1em;text-transform:uppercase}
.pl-art .pa-it .s b{font-weight:900;font-size:66px;line-height:1;font-stretch:28%}
.pl-art .pa-it .s i{font-weight:800;font-size:24px;line-height:1;font-style:normal;text-align:center}
.pl-art .pa-it .b{padding:20px 26px;display:flex;flex-direction:column;justify-content:center;gap:8px;min-width:0;flex:1}
.pl-art .pa-it .b b{font-weight:800;font-size:38px;line-height:1.12;font-stretch:85%;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.pl-art .pa-it .b span{font-weight:500;font-size:26px;line-height:1.2;color:#4b4844;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pl-art .pa-foot{position:relative;margin-top:28px;display:flex;justify-content:space-between;align-items:flex-end;gap:30px;font-weight:600;font-size:26px;line-height:1.3}
.pl-art .pa-foot b{display:block;font-weight:900;font-size:44px;line-height:1;font-stretch:30%;text-transform:uppercase;margin-bottom:6px}
.pl-art .pa-foot code{font:700 24px/1.3 ui-monospace,Menlo,Consolas,monospace;word-break:break-all}
.pl-art .pa-foot .mark{flex:none;width:128px;height:128px;border:4px solid #1c1b1a;border-radius:24px;display:flex;align-items:center;justify-content:center;background:#fff}
.pl-art .pa-foot .mark svg{width:84px;height:84px}`;
  function posterHTML() {
    const r = rank(answers), h = headline(answers), acc = r.picks[0]?.c[0] || "inne";
    const st = answers.filter(a => a.q !== "kiedy" && said(a) && a.v !== "cokolwiek").map((a, k) => {
      const cat = a.q === "co" ? MOODS.find(m => m.v === a.v.split("+")[0])?.cat : null;
      return `<span style="--r:${[-3, 2, -1.5, 2.5][k % 4]}deg;background:${cat ? `var(--k-${cat})` : "#fff"}">${esc(a.short)}</span>`;
    }).join("");
    const items = r.picks.slice(0, 3).map(e => { const [a, b, c] = stubParts(e);
      return `<div class="pa-it"><div class="s" style="background:var(--ka-${e.c[0]});color:var(--koa-${e.c[0]})"><small>${a}</small><b>${b}</b><i>${esc(c)}</i></div>
        <div class="b"><b>${esc(e.t)}</b><span>${esc(e.pn || e.town || "")}${e.fs ? " · wstęp wolny" : ""}</span></div></div>`; }).join("");
    return `<div class="pl-art"><div class="pa-shape" style="background:var(--k-${acc})"></div>
      <div class="pa-brand"><span class="lg">${LOGO}</span>Tarnów – wydarzenia</div>
      <h1>${esc(h.big)}</h1><div class="pa-when">${esc(h.small)}</div><div class="pa-stamps">${st}</div>
      <div class="pa-list">${items}</div>
      <div class="pa-foot"><div><b>Co robić? Zaplanuj swój</b><code>${esc(location.host + path(answers, true))}</code></div><span class="mark">${SLUP}</span></div></div>`;
  }
  // The poster as a PNG: drawn by the browser from an SVG with the poster inside (foreignObject); its font is
  // fetched from Google Fonts for just the poster's letters and embedded, since an SVG image loads nothing itself.
  async function fontFace(text) {
    try {
      const css = await (await fetch(`https://fonts.googleapis.com/css2?family=Roboto+Flex:opsz,wdth,wght@8..144,25..151,100..1000&text=${encodeURIComponent(text)}`)).text();
      const url = /url\((https:[^)]+)\)/.exec(css)?.[1];
      if (!url) return "";
      const blob = await (await fetch(url)).blob();
      const data = await new Promise(ok => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(blob); });
      return `@font-face{font-family:"Roboto Flex";src:url(${data});font-weight:100 1000;font-stretch:25% 151%}`;
    } catch { return ""; }
  }
  async function posterPNG() {
    const html = posterHTML();
    const text = [...new Set((html.replace(/<[^>]+>/g, " ") + "ŚĆŻŹĄĘÓŁŃśćżźąęółń0123456789–·").split(""))].join("");
    const face = await fontFace(text);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1350"><foreignObject width="1080" height="1350"><div xmlns="http://www.w3.org/1999/xhtml"><style>${face}${POSTER_CSS}</style>${html.replace(/<br>/g, "<br/>").replace(/<svg(?![^>]*xmlns)/g, '<svg xmlns="http://www.w3.org/2000/svg"')}</div></foreignObject></svg>`;
    const img = new Image();
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
    await img.decode();
    const cv = document.createElement("canvas");
    cv.width = 1080; cv.height = 1350;
    const ctx = cv.getContext("2d");
    ctx.drawImage(img, 0, 0);
    await new Promise(r => setTimeout(r, 60));
    ctx.drawImage(img, 0, 0);  // Safari draws the embedded font only the second time
    return new Promise((ok, bad) => cv.toBlob(b => (b ? ok(b) : bad(new Error("toBlob"))), "image/png"));
  }
  const fileName = () => "plan-" + path(answers, true).split("/").filter(Boolean).slice(1).join("-").slice(0, 60) + ".png";
  function drawShare() {
    const sh = pl.parentNode.querySelector(".pl-sheet"), url = location.origin + path(answers, true), wide = innerWidth >= 900;
    if (!document.getElementById("pl-poster-css")) document.head.insertAdjacentHTML("beforeend", `<style id="pl-poster-css">${POSTER_CSS}</style>`);
    // the preview as large as fits without scrolling the sheet: phones keep ~270 px for the rest, wide screens put it beside
    const W = Math.round(Math.min(wide ? 420 : innerWidth - 36, (wide ? innerHeight * .86 - 110 : innerHeight * .96 - 270) * 1080 / 1350)), sc = W / 1080;
    sh.innerHTML = `<div class="pl-grab"></div><h3>Udostępnij plan</h3><div class="pl-sh-grid">
      <div class="pl-pv" style="width:${W}px;height:${Math.round(1350 * sc)}px">${posterHTML().replace('class="pl-art"', `class="pl-art" style="transform:scale(${sc})"`)}</div>
      <div class="pl-sh-side"><div class="pl-sh-url"><code>${esc(url.replace(/^https?:\/\//, ""))}</code><button class="pl-bt pl-txt" data-pl="copy"><span class="ms">content_copy</span>Kopiuj</button></div>
        <div class="pl-sh-act"><button class="pl-bt pl-ink" data-pl="sys"><span class="ms">ios_share</span>Udostępnij</button><button class="pl-bt pl-alt" data-pl="png"><span class="ms">download</span>Zapisz obraz</button><button class="pl-bt pl-txt" data-pl="shut">Zamknij</button></div></div></div>`;
    const title = `${headline(answers).big} w Tarnowie`;
    sh.querySelector('[data-pl="copy"]').onclick = () => { navigator.clipboard?.writeText(url).then(() => toast("Skopiowano link"), () => toast(url)); };
    sh.querySelector('[data-pl="shut"]').onclick = closeShare;
    sh.querySelector('[data-pl="png"]').onclick = async () => {
      toast("Rysujemy plakat…");
      try {
        const b = await posterPNG(), a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(b), download: fileName() });
        document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
        toast("Zapisano obraz");
      } catch { toast("Nie udało się narysować obrazu"); }
    };
    sh.querySelector('[data-pl="sys"]').onclick = async () => {
      if (!navigator.share) { navigator.clipboard?.writeText(url); return toast("Skopiowano link"); }
      try {
        const file = new File([await posterPNG()], fileName(), { type: "image/png" });
        const data = { title, text: `${title}: ${url}`, url, files: [file] };
        if (navigator.canShare?.(data)) return await navigator.share(data);
      } catch (e) { if (e.name === "AbortError") return; }
      navigator.share({ title, url }).catch(() => {});
    };
  }
  function openShare() {
    const sh = pl.parentNode.querySelector(".pl-sheet"), sc = pl.parentNode.querySelector(".pl-scrim");
    sh.hidden = false; sc.hidden = false; drawShare();
    requestAnimationFrame(() => { sh.classList.add("pl-up"); sc.classList.add("pl-up"); });
    sc.onclick = closeShare;
  }
  function closeShare() {
    const sh = pl.parentNode.querySelector(".pl-sheet"), sc = pl.parentNode.querySelector(".pl-scrim");
    sh.classList.remove("pl-up"); sc.classList.remove("pl-up");
    setTimeout(() => { sh.hidden = true; sc.hidden = true; }, 420);
  }
  function toast(t) {
    const el = pl.parentNode.querySelector(".pl-toast");
    el.textContent = t; el.classList.add("pl-up"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.remove("pl-up"), 2400);
  }

  /* ---------- an address: /co-robic/weekend/muzyka/ (prerendered page, 404.html, or back/forward) ----------
     Parts in any order: each is offered to the question it answers; a question no part answers is "wszystko jedno"
     while parts are still waiting, and asked when none are left. Pinned forms (weekend-2026-12-19, 2026-12-18) read too. */
  function fromPath(p) {
    const segs = decodeURIComponent(p).replace(/^\/co-robic\/?/, "").split("/").filter(Boolean);
    if (!pl || pl.hidden) show_();
    answers = []; steps = []; cur = -1; sel = new Set();
    const left = new Set(segs);
    const known = sg => /^\d{4}-\d\d-\d\d$|^blisko-\d+-km$/.test(sg) || EV.some(e => e.town && slug(e.town) === sg) ||
      Object.values(Q).some(q => q.any?.v === sg || q.opts(EV, {}).some(o => sg.split("+").includes(o.v) || o.v === sg.replace(/-\d{4}(-\d\d-\d\d)?$/, "")));
    [...left].forEach(sg => known(sg) || left.delete(sg));  // a part no question knows would hold every later one at "wszystko jedno"
    const match = (key, n, sg) => {
      const q = Q[key];
      if (q.any && sg === q.any.v) return { v: sg, short: q.any.label, icon: q.any.icon, test: null };
      if (q.multi) {
        const os = n.o.filter(x => sg.split("+").includes(x.v));
        if (!os.length) return null;
        const w = o => o.w || o.label.split(",")[0], short = os.length > 1 ? os.map(w).join(" + ") : os[0].label;
        return q.unlock ? { v: sg, short, icon: os[0].icon, test: null, inc: os.flatMap(x => x.groups) } : { v: sg, short, icon: os[0].icon, test: e => os.some(x => x.test(e)) };
      }
      const base = sg.replace(/-\d{4}(-\d\d-\d\d)?$/, "");  // weekend-2026-12-19 → weekend, swieta-2026 → swieta
      let o = n.o.find(x => x.v === sg || (key === "kiedy" && x.v === base));
      if (!o && key === "kiedy" && /^\d{4}-\d\d-\d\d$/.test(sg)) { const w = dayWindow(new Date(sg + "T00:00")); o = { ...w, short: w.label, icon: "event", test: e => inWin(e, w) }; }
      if (!o && key === "gdzie") {
        const km = /^blisko-(\d+)-km$/.exec(sg), town = EV.find(e => !e.tw && e.town && slug(e.town) === sg)?.town;
        if (km) o = { v: sg, short: `Do ${km[1]} km`, icon: "my_location", test: e => !!e.geo && dist(userPos?.c || RYNEK, e.geo) <= +km[1] };
        else if (town) o = { v: sg, short: town, icon: "pin_drop", test: e => !e.tw && e.town === town };
      }
      return o && o.test ? { v: o.v, short: o.short || o.label, icon: o.icon, test: o.test, opt: o } : null;
    };
    for (let guard = 0; guard < 12 && left.size; guard++) {
      const n = next(answers);
      if (!n.q) break;
      let a = null;
      for (const sg of left) if ((a = match(n.q, n, sg))) { left.delete(sg); break; }
      const q = Q[n.q];
      if (!a) a = { v: q.any?.v || "obojetnie", short: q.any?.label || "Wszystko jedno", icon: q.any?.icon || "all_inclusive", test: null };
      steps.push({ q: n.q, o: n.o, R: n.R });
      answers.push({ q: n.q, ...a });
      memo[n.q] = a.v;
    }
    const n = next(answers);
    steps.push(n.q ? { q: n.q, o: n.o, R: n.R } : { res: true });
    stage.innerHTML = "";
    cur = -1;
    show(steps.length - 1, "fwd", false);
    history.replaceState({ pl: steps.length - 1 }, "", path(answers));
    hstack = [steps.length - 1];
  }

  window.Planer = { open, close, poster: posterPNG };
  button()?.addEventListener("click", open);
  // A /co-robic/ page (planer.py on_calendar): the calendar, already at "/", the planner's address noted by the page;
  // an older page without that note opens from its own address.
  const start = window.PLANER_PATH || (location.pathname.startsWith("/co-robic/") ? location.pathname : null);
  if (start) {
    homeURL = location.pathname.startsWith("/co-robic/") ? "/" : location.pathname + location.search + location.hash;
    fromPath(start);
  }
})();
