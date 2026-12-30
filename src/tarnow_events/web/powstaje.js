// /co-tu-powstaje/ (powstaje.py): the places on a map of their own and in a list; a place opens beside the map. Its widgets
// (Oś czasu, the yellow board, Kronika, the date tiles) are Informacje's: informacje.js, loaded after this file as a
// library (INFO.lib). What that file takes from the calendar's page is given here first.
"use strict";
window.INFO = {lib: true};
const MONTHS_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia"];
const todayKey = () => new Date().toLocaleDateString("sv", {timeZone: "Europe/Warsaw"});
const catVars = () => "";  // the kind's colours are set on #cpDet
const dlg = document.getElementById("cpDet");
const favHTML = (url, name, cls = "fav") => { let h = ""; try { h = new URL(url).hostname.replace(/^www\./, ""); } catch {}
  return `<img class="${cls}" src="/ikony/${encodeURIComponent(h)}.png" alt="" loading="lazy" onerror="this.remove()">`; };
/*__SPRING__*/
/*__MOTYW__*/
addEventListener("DOMContentLoaded", async () => {
  const {W, MS, H, D, fd, longDate, sec, streetView, fitOs, nameplateFont} = window.InfoWidgets;
  Object.assign(MS, {wniosek: {ic: "description"}, pozwolenie: {ic: "verified"}, przetarg: {ic: "gavel"}});
  const TY = {m: "Mieszkania", u: "Sklepy i usługi", p: "Publiczne", f: "Firmy i hale"}, TIC = {m: {ic: "apartment"}, u: {ic: "storefront"}, p: {ic: "account_balance"}, f: {ic: "warehouse"}, d: {ic: "holiday_village"}};
  const $ = s => document.querySelector(s), HOME = "/co-tu-powstaje/", web = location.protocol.startsWith("http"), body = document.body;
  document.fonts?.load('20px "Material Symbols Rounded"').finally(() => document.documentElement.classList.add("icons"));
  let data; try { data = await (await fetch(body.dataset.json)).json(); } catch { return; }  // the text list stays
  const ALL = data.items, BY = Object.fromEntries(ALL.map(i => [i.id, i]));
  const on = new Set(Object.keys(TY));  // the kinds shown: a click switches its own one, nothing else (owner, 29.12.2026)
  let map = null, sel = "", from = null;
  const SHOWN = ALL.filter(i => !i.hide), planTxt = s => s.length === 10 ? longDate(s) : s.length === 7 ? new Date(s + "-15").toLocaleDateString("pl", {month: "long", year: "numeric"}) : s;
  const road = it => it.ul ? "ul. " + it.ul : "Tarnów", place = it => road(it) + (it.offer?.n ? " · " + it.offer.n : ""), phone = () => innerWidth <= 800;

  // how it stands: the list's badge, the permit box's word
  const ST = {budowa: ["W budowie", "w budowie"], umowa: ["Wykonawca wybrany", "umowa podpisana"], przetarg: ["Przetarg", "przetarg"], przed: ["Przed budową", "przed budową"]};
  const zl = v => Math.round(v).toLocaleString("pl") + " zł", BZP = id => "https://ezamowienia.gov.pl/mo-client-board/bzp/notice-details/id/" + encodeURIComponent(id);

  // the plot's own outline, north up
  function plan(it) {
    if (!it.g.length) return `<span class="cp-pl"><span class="ms">location_on</span></span>`;
    const k = Math.cos(50.01 * Math.PI / 180), pts = it.g.flat(), xs = pts.map(p => p[0] * k), ys = pts.map(p => p[1]), x0 = Math.min(...xs), y1 = Math.max(...ys), f = v => (v * 1e6).toFixed(0);
    return `<span class="cp-pl"><svg viewBox="0 0 ${f(Math.max(...xs) - x0)} ${f(y1 - Math.min(...ys))}" aria-hidden="true"><path d="${it.g.map(r => "M" + r.map(p => f(p[0] * k - x0) + " " + f(y1 - p[1])).join("L") + "Z").join("")}"/></svg></span>`;
  }
  const row = it => `<a class="cp-row t-${it.t}${it.id === sel ? " on" : ""}" href="${HOME}${it.id}/" data-id="${H(it.id)}">${plan(it)}<span><b>${H(it.title)}</b><small>${H(place(it))}</small><small>${it.st === "gotowe" ? `<em class="cp-st g">Gotowe</em>` : ST[it.st] ? `<em class="cp-st${it.st === "budowa" ? "" : " p"}">${ST[it.st][0]}</em>${it.plan ? " otwarcie: " + planTxt(it.plan) : ""}` : "Pozwolenie " + fd(it.d, true)}</small></span></a>`;
  // the search: every word typed, anywhere in what the place is known by, with or without Polish letters
  const bare = s => s.toLowerCase().replace(/ł/g, "l").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const TXT = new Map(SHOWN.map(i => [i, bare([i.title, i.ul && "ul. " + i.ul, i.inw, i.of, i.nr, TY[i.t], i.offer?.n, ...(i.names || []), i.bzp?.b?.who, i.bzp?.p?.who, i.st === "gotowe" ? "gotowe" : ST[i.st]?.[0]].filter(Boolean).join(" "))]));
  // the finished ones are out of the list and the map until asked for, or looked for by a word (owner, 29.12.2026)
  let q = [], done = false; const found = i => q.every(w => TXT.get(i).includes(w)), hit = i => found(i) && (done || q.length > 0 || i.st !== "gotowe");
  // on the map: the chosen kinds without the long finished ones, and the open place whatever it is
  const sift = () => { if (map?.getLayer("cp-p")) for (const l of ["cp-a", "cp-l", "cp-p", "cp-n"]) map.setFilter(l, ["any", ["==", ["get", "id"], sel], ["all", ["!", ["get", "h"]], ["in", ["get", "id"], ["literal", SHOWN.filter(hit).map(i => i.id)]], ["in", ["get", "t"], ["literal", [...on]]]]]); };
  const again = () => { draw(); if (phone() && main.classList.contains("li")) { left = 0; if (scrollY > listTop()) scrollTo(0, listTop()); } };  // other places: from the list's first one
  function draw() {
    $(".cp-fil").innerHTML = Object.entries(TY).map(([k, v]) => `<button class="t-${k}" data-f="${k}" aria-pressed="${on.has(k)}"><i></i><span class="ms">${TIC[k].ic}</span><span class="l">${v.replace(" i ", " i\u00a0")}</span> <b>${SHOWN.filter(i => i.t === k && hit(i)).length}</b></button>`).join("");
    const years = {}; for (const i of SHOWN) if (on.has(i.t) && hit(i)) (years[i.st === "gotowe" ? "Gotowe" : i.d.slice(0, 4)] ||= []).push(i);
    const ready = q.length ? 0 : SHOWN.filter(i => i.st === "gotowe" && on.has(i.t)).length, button = `<h3 class="cp-y"><button type="button" data-done aria-expanded="${done}">Gotowe (${ready})<span class="ms">expand_more</span></button></h3>`;
    $(".cp-list").innerHTML = Object.keys(years).sort((a, b) => (a === "Gotowe") - (b === "Gotowe") || b.localeCompare(a)).map(y => (y === "Gotowe" && ready ? button : `<h3 class="cp-y">${y}</h3>`) + years[y].map(row).join("")).join("") + (ready && !done ? button : "")
      + (Object.keys(years).length || ready ? "" : `<p class="cp-none" role="status">${on.size ? `Nic nie znaleziono.${on.size < 4 ? " Szukasz tylko w wybranych rodzajach." : ""}` : "Wszystkie rodzaje są wyłączone. Włącz któryś powyżej."}</p>`)
      + `<p class="cp-src">Źródło: <a href="https://wyszukiwarka.gunb.gov.pl/" target="_blank" rel="noopener">rejestr pozwoleń GUNB</a>, stan na ${longDate(data.read)}. Obrysy działek: GUGiK. Bez pojedynczych domów, sieci i drobnych robót.</p>`;
    sift();
  }

  // ---------- a place ----------
  const tile = s => { const d = D(s); return `<div class="wtile"><span>${MONTHS_GEN[d.getMonth()].slice(0, 3)}</span><b>${d.getDate()}</b><span>${d.getFullYear()}</span></div>`; };
  const plots = it => { const l = it.dz.map(d => { const [, o, n] = d.split("."); return `${n} (obręb ${o})`; }); return l.slice(0, 3).join(", ") + (l.length > 3 ? ` i ${l.length - 3} więcej` : ""); };
  // how it stands, as stops on Oś czasu: the state is shown there and in the permit box's label, nowhere in words
  function stages(it) {
    const out = [...it.milestones], b = it.bzp?.b || {}, add = (d, t, n) => { if (d && !out.some(m => m.t === t && m.d === d)) out.push({d, t, n}); }, over = out.some(m => m.t === "koniec");
    if (it.st === "przetarg") add(b.d || it.sd, "przetarg", b.s === "off" ? "przetarg unieważniony" : "przetarg na wykonawcę");
    add(b.sign, "umowa", "umowa z wykonawcą");
    if (it.st === "umowa" && !b.sign) add(it.sd, "umowa", "umowa z wykonawcą");
    if (it.st === "przed") add(it.sd, "opoznienie", "jeszcze przed budową");
    if (it.st === "budowa") add(it.sd, "start", "w budowie");
    if (it.st === "gotowe") { if (!over && !it.nd) add(it.sd, "koniec", "gotowe"); }
    else if (it.plan && !over) add(it.plan.length === 10 ? it.plan : planTxt(it.plan), "koniec", "planowane otwarcie");
    else if (b.due > todayKey() && !b.done) add(b.due, "koniec", "termin robót");
    else if (it.ew) add(it.ew, "koniec", "budynek w ewidencji miasta");
    return out;
  }
  // where it all comes from, at the very bottom
  const sources = it => `<p class="cp-from">${it.su ? `Stan budowy: <a href="${H(it.su)}" target="_blank" rel="noopener">${H(it.sn || "artykuł")}</a>${it.nd ? "" : ", " + fd(it.sd, true)}. ` : ""}Pozwolenie: <a href="https://wyszukiwarka.gunb.gov.pl/" target="_blank" rel="noopener">rejestr GUNB</a>, stan na ${fd(data.read, true)}.${it.ap && it.g.length ? " Działek z pozwolenia już nie ma w ewidencji, na mapie jest dzisiejsza działka tej inwestycji." : it.g.length ? "" : " Miejsce na mapie jest przybliżone."}</p>`;
  // a public body's contract, from the state's bulletin of tenders
  const tender = t => { if (!t) return "";
    const b = t.b || {}, p = t.p, day = s => s ? longDate(s) : "", open = !b.sign && !b.who;
    const nums = [[b.val && zl(b.val), "wartość umowy"], [b.paid && zl(b.paid), "zapłacono"], [day(b.sign), "umowa podpisana"], [day(b.done), "roboty wykonane"], [open && day(b.d), "przetarg ogłoszony"], [open && day(b.until), "termin składania ofert"],
      [!b.done && day(b.due), open ? "termin robót" : "termin zakończenia"], [b.offers, "złożone oferty"], [t.off, t.off === 1 ? "wcześniejszy przetarg bez umowy" : "wcześniejsze przetargi bez umowy"]].filter(x => x[0]);
    const n = b.id ? b : p;
    return `<section class="wg cp-inw" aria-label="Przetarg i umowa">${sec("gavel", "Przetarg i umowa")}${b.who ? `<p class="cp-who"><small>Wykonawca</small><b>${H(b.who)}</b></p>` : ""}
      ${nums.length ? `<dl>${nums.map(([v, k]) => `<div><dt>${H(k)}</dt><dd>${H(String(v))}</dd></div>`).join("")}</dl>` : ""}
      ${p ? `<p class="cp-who${b.id ? " l" : ""}"><small>Projekt${p.val ? ", " + zl(p.val) : ""}${p.sign ? ", umowa z " + fd(p.sign, true) : ""}</small><b>${H(p.who || "")}</b></p>` : ""}
      <a class="cp-web" href="${BZP(n.id)}" target="_blank" rel="noopener"><span class="ms">receipt_long</span><span><b>Ogłoszenie</b><small>Biuletyn Zamówień Publicznych</small></span><span class="ms">open_in_new</span></a></section>`; };
  // the investor's own words, apart from the register's facts
  const HAS = {winda: {ic: "elevator", t: "winda"}, garaz: {ic: "garage", t: "garaż podziemny"}, plac: {ic: "toys", t: "plac zabaw"}, komorki: {ic: "inventory_2", t: "komórki lokatorskie"},
    uslugi: {ic: "storefront", t: "lokale usługowe"}, slonce: {ic: "solar_power", t: "fotowoltaika"}, zielen: {ic: "park", t: "zieleń"}, rowery: {ic: "pedal_bike", t: "miejsce na rowery"},
    monitoring: {ic: "videocam", t: "monitoring"}, balkony: {ic: "balcony", t: "balkony lub tarasy"}, ogrodki: {ic: "yard", t: "ogródki"}, restauracja: {ic: "restaurant", t: "restauracja"}, konferencje: {ic: "groups", t: "sale konferencyjne"},
    silownia: {ic: "fitness_center", t: "siłownia"}, spa: {ic: "spa", t: "spa"}, basen: {ic: "pool", t: "basen"}, sklepy: {ic: "shopping_bag", t: "sklepy"}, biura: {ic: "work", t: "biura"},
    magazyn: {ic: "warehouse", t: "magazyn"}, ladowanie: {ic: "ev_station", t: "ładowanie aut elektrycznych"}};
  const hostOf = u => new URL(u).hostname.replace(/^www\./, "");
  // the site's own icon; its first letter when it could not be had
  const icon = u => (data.icons || []).includes(hostOf(u)) ? `<span class="cp-fav">${favHTML(u, "", "")}</span>` : `<span class="cp-fav l" aria-hidden="true">${H(hostOf(u)[0])}</span>`;
  const home = u => `<a class="cp-web" href="${H(u)}" target="_blank" rel="nofollow noopener">${icon(u)}<span><b>Strona inwestora</b><small>${H(hostOf(u))}</small></span><span class="ms">open_in_new</span></a>`;
  const offer = (o, site) => { if (!o) return site ? `<section class="cp-solo" aria-label="Strona inwestora">${home(site)}</section>` : "";
    const gov = o.u.startsWith("https://dane.gov.pl/"), host = hostOf(o.u);
    const nums = [[o.m, "mieszkań"], [!o.m && o.c, `mieszkań w cenniku z ${o.cd ? fd(o.cd.slice(0, 10), true) : ""}`], [o.g && "Gotowy", "budynek, według inwestora"], [o.pt, o.f ? "planowane otwarcie" : "planowane oddanie"], ...(o.f || []).map(([k, v]) => [v, k]), [o.s && `${o.s[0]}–${o.s[1]} m²`, "powierzchnia mieszkań"],
      [o.k, "kondygnacje"], [o.p, "miejsca parkingowe"]].filter(x => x[0]);
    const link = (u, ic, t) => u ? `<a href="${H(u)}" target="_blank" rel="nofollow noopener"><span class="ms">${ic}</span>${t}</a>` : "";
    return `<section class="wg cp-inw" aria-label="Co podaje inwestor">${sec("apartment", "Co podaje inwestor")}${o.n ? `<h3>${H(o.n)}</h3>` : ""}
      ${nums.length ? `<dl>${nums.map(([v, k]) => `<div><dt>${H(k)}</dt><dd>${H(String(v))}</dd></div>`).join("")}</dl>` : ""}
      ${o.h ? `<ul>${o.h.map(k => HAS[k]).filter(Boolean).map(x => `<li><span class="ms">${x.ic}</span>${x.t}</li>`).join("")}</ul>` : ""}
      <a class="cp-web" href="${H(o.u)}" target="_blank" rel="nofollow noopener">${gov ? `<span class="ms">receipt_long</span>` : icon(o.u)}<span><b>${gov ? "Cennik dewelopera" : "Strona inwestycji"}</b><small>${H(host)}</small></span><span class="ms">open_in_new</span></a>
      ${o.lg || o.lm ? `<div class="cp-more">${link(o.lg, "photo_library", "Wizualizacje")}${link(o.lm, "grid_view", "Mieszkania")}</div>` : ""}
      ${site && hostOf(site) !== host ? `<div class="cp-more"><a href="${H(site)}" target="_blank" rel="nofollow noopener">${icon(site)}Strona inwestora</a></div>` : ""}</section>`; };
  function detail(it) {
    const rec = {...it, milestones: stages(it), run: it.st === "budowa", what: it.title, place: road(it), town: "Tarnów", updated: data.read, krl: "Co tu powstaje", invest: {Inwestor: it.inw},
      tab: [["Kubatura", it.m3 ? it.m3.toLocaleString("pl") + " m³" : ""], ["Pozwolenie", `nr ${it.nr} z ${longDate(it.d)}`], ["Wydał", it.org], ["Działki", plots(it)]]};
    const app = it.milestones.find(m => m.t === "wniosek");
    return `<button class="closex sl" data-close aria-label="Zamknij"><span class="ms">close</span></button>
    <div class="isheet"><header class="pst ha nh"><span class="nik"><span class="ms f">${TIC[it.dom ? "d" : it.t].ic}</span></span><div class="ptx"><span class="pk">${TY[it.t]}</span><h2>${H(it.title)}</h2><p class="pp">${H(place(it))}</p></div></header>
    <div class="ibody">${it.at ? `<div class="cp-two"><a class="cp-go" href="https://www.google.com/maps/dir/?api=1&destination=${it.at[1]},${it.at[0]}" target="_blank" rel="noopener"><span class="ms">directions</span>Trasa</a>${streetView(it.at, "cp-go cp-sv")}</div>` : ""}<section class="wbox wterm"><div class="wtiles">${tile(it.d)}</div><div class="wtx"><span class="plab">Pozwolenie na budowę</span><div class="wtime">${longDate(it.d)}</div>
      <div class="wdate">${it.first !== it.d ? "pierwsze: " + fd(it.first, true) : app ? "wniosek: " + fd(app.d, true) : ""}</div></div><span class="wrel${it.st === "gotowe" ? " st-konczy" : it.st === "budowa" ? " st-trwa" : ""}">${it.st === "gotowe" ? "gotowe" : ST[it.st]?.[1] || "wydane"}</span></section>
    ${W.os(rec)}${tender(it.bzp)}${offer(it.offer, it.site)}${W.tablica(rec)}<details class="cp-of"><summary>Pełna nazwa z rejestru</summary><p>${H(it.of)}</p></details>${W.kronika(rec)}${sources(it)}</div></div>
    <div class="actions keys"><button class="key" data-copy><span class="ms">link</span>Kopiuj link</button><a class="key pri" href="https://wyszukiwarka.gunb.gov.pl/" target="_blank" rel="noopener"><span class="ms">open_in_new</span>Rejestr GUNB</a></div>`;
  }
  const mark = () => { document.querySelectorAll(".cp-row").forEach(e => e.classList.toggle("on", e.dataset.id === sel)); if (map?.getLayer("cp-s")) { map.setFilter("cp-s", ["==", ["get", "id"], sel]); sift(); } };
  function show(id, push = true) {
    const it = BY[id]; if (!it) return;
    if (!sel) from = document.activeElement;
    sel = id; nameplateFont(); dlg.className = "t-" + it.t; dlg.innerHTML = detail(it); dlg.hidden = false; fitOs(dlg); dlg.focus({preventScroll: true}); mark();
    if (push && web) history.pushState({id}, "", HOME + id + "/");
    document.title = it.title + " · co tu powstaje · Tarnów";
    frame(); fly(it);
  }
  const frame = () => { if (phone()) map?.resize(); };  // a phone: the open place's map is at the top of the screen
  const fly = it => map?.flyTo({center: it.at, zoom: it.g.length ? 16.2 : 15, duration: matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 900});
  function hide(push = true) {
    if (!sel) return;
    const id = sel; sel = ""; dlg.hidden = true; dlg.innerHTML = ""; mark(); frame(); document.title = "Co tu powstaje? Nowe budowy w Tarnowie na mapie";
    if (push && web) history.pushState({}, "", HOME);
    (from?.isConnected ? from : document.querySelector(`.cp-row[data-id="${id}"]`))?.focus({preventScroll: true});
  }
  const box = $("#cpQ");
  box.addEventListener("input", () => { q = bare(box.value).split(/\s+/).filter(Boolean); again(); });
  box.addEventListener("keydown", e => { if (e.key === "Enter") { box.blur();  } else if (e.key === "Escape" && box.value) { e.stopPropagation(); box.value = ""; box.dispatchEvent(new Event("input")); } });
  addEventListener("popstate", () => { const id = location.pathname.slice(HOME.length).replace(/\/$/, ""); BY[id] ? show(id, false) : hide(false); });
  addEventListener("keydown", e => { if (e.key === "Escape") hide(); });
  // a phone: a tap on the dimmed page closes the place, and does nothing else; the map above it still works
  document.addEventListener("click", e => { if (sel && phone() && !dlg.contains(e.target) && !$("#cpMap").contains(e.target)) { e.preventDefault(); e.stopPropagation(); hide(); } }, true);
  document.addEventListener("click", e => {
    if (e.target.closest("[data-done]")) { done = !done; draw(); $("[data-done]").focus({preventScroll: true}); return; }
    const f = e.target.closest("[data-f]"), r = e.target.closest(".cp-row");
    if (f) { const k = f.dataset.f; on.has(k) ? on.delete(k) : on.add(k); again(); }
    else if (r && !(e.ctrlKey || e.metaKey || e.shiftKey || e.button)) { e.preventDefault(); show(r.dataset.id); }
    else if (e.target.closest("[data-close]")) hide();
    else if (e.target.closest("[data-copy]")) navigator.clipboard?.writeText(new URL(HOME + sel + "/", location.href).href).then(() => { const t = $("#toast"); t.textContent = "Skopiowano link"; t.classList.add("show"); setTimeout(() => t.classList.remove("show"), 2200); });
  });
  // a phone: the map or the list; the list opens again where it was left
  const main = $(".cp-main"), listTop = () => $(".cp-list").getBoundingClientRect().top + scrollY - $(".cp-hd").offsetHeight + 50;
  let left = 0;
  main.classList.add("ma");
  const turn = v => {
    const li = v === "li"; if (li === main.classList.contains("li")) return;
    if (!li) left = scrollY;
    main.classList.toggle("li", li); main.classList.toggle("ma", !li); document.querySelectorAll(".cp-sw button").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === v));
    scrollTo(0, li ? left : 0); map?.resize();
  };
  $(".cp-sw").addEventListener("click", e => { const b = e.target.closest("button"); if (b) turn(b.dataset.v); });
  new IntersectionObserver(([e]) => $(".cp-hd").classList.toggle("up", e.isIntersecting), {rootMargin: "0px 0px -45% 0px"}).observe($(".foot-page"));
  draw();
  const first = body.dataset.open; if (BY[first]) show(first, false);

  // ---------- the map ----------
  if (!window.maplibregl) return;
  map = window.cpMap = new maplibregl.Map({container: "cpMap", style: pageTheme.style(), center: BY[first]?.at || [20.975, 50.018], zoom: BY[first] ? 16.2 : phone() ? 11.6 : 12.6,
    attributionControl: {compact: true}, cooperativeGestures: false});
  map.addControl(new maplibregl.NavigationControl({showCompass: false}), "bottom-right");
  if (sel) frame();
  pageTheme.follow(map);
  map.on("style.load", () => {  // again after each change of the theme
    const DARK = pageTheme.dark();
    if (map.getLayer("poi_transit")) map.setLayoutProperty("poi_transit", "visibility", "none");
    if (!DARK) for (const [id, p] of Object.entries(SPRING)) if (map.getLayer(id)) for (const [k, v] of Object.entries(p)) map.setPaintProperty(id, k, v);
    const css = getComputedStyle(body), col = ["match", ["get", "t"], ...["m", "u", "p"].flatMap(k => [k, css.getPropertyValue("--" + k).trim()]), css.getPropertyValue("--f").trim()];
    const props = i => ({id: i.id, t: i.t, n: i.title, h: !!i.hide, st: i.st || "", r: i.m3 > 5e4 ? 11 : i.m3 > 1e4 ? 8.5 : 6.5}), fc = f => ({type: "geojson", data: {type: "FeatureCollection", features: f}});
    map.addSource("cp-g", fc(ALL.filter(i => i.g.length).map(i => ({type: "Feature", properties: props(i), geometry: {type: "MultiPolygon", coordinates: i.g.map(r => [r])}}))));
    map.addSource("cp-c", fc(ALL.map(i => ({type: "Feature", properties: props(i), geometry: {type: "Point", coordinates: i.at}}))));
    map.addLayer({id: "cp-a", type: "fill", source: "cp-g", paint: {"fill-color": col, "fill-opacity": .38}});
    map.addLayer({id: "cp-l", type: "line", source: "cp-g", paint: {"line-color": col, "line-width": 2.5}});
    map.addLayer({id: "cp-s", type: "line", source: "cp-g", filter: ["==", ["get", "id"], sel], paint: {"line-color": DARK ? "#fff" : "#1c1b1a", "line-width": 4}});
    map.addLayer({id: "cp-p", type: "circle", source: "cp-c", paint: {"circle-color": col, "circle-radius": ["get", "r"], "circle-stroke-color": "#fff", "circle-stroke-width": 2.5, "circle-opacity": ["case", ["==", ["get", "st"], "gotowe"], .5, 1]}});
    map.addLayer({id: "cp-n", type: "symbol", source: "cp-c", minzoom: 13.6, layout: {"text-field": ["get", "n"], "text-font": ["Noto Sans Bold"], "text-size": 13, "text-anchor": "top", "text-offset": [0, 1], "text-max-width": 11},
      paint: {"text-color": "#1c1b1a", "text-halo-color": "#fff", "text-halo-width": 2}});
    mark();
  });
  for (const l of ["cp-p", "cp-a", "cp-n"]) { map.on("mouseenter", l, () => map.getCanvas().style.cursor = "pointer"); map.on("mouseleave", l, () => map.getCanvas().style.cursor = ""); }
  // one place a click: a dot before the plot under it
  map.on("click", e => { const hit = ["cp-p", "cp-n", "cp-a"].map(l => map.queryRenderedFeatures(e.point, {layers: [l]})[0]).find(Boolean); if (hit) show(hit.properties.id); });
});
