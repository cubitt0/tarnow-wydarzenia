// /informacje/utrudnienia/ (informacje/site.py): the road works on a map of their own and in a list, as /co-tu-powstaje/; a work
// opens beside the map, at its own address (/informacje/<date>/<slug>/). Its widgets are Informacje's: informacje.js, loaded after
// this file as a library (INFO.lib). What that file takes from the calendar's page is given here first.
"use strict";
window.INFO = {lib: true, crest: document.getElementById("crest").innerHTML};
const MONTHS_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września", "października", "listopada", "grudnia"];
const todayKey = () => new Date().toLocaleDateString("sv", {timeZone: "Europe/Warsaw"});
const catVars = () => "";  // the kind's colours are set on #cpDet
const dlg = document.getElementById("cpDet");
const favHTML = (url, name, cls = "fav") => { let h = ""; try { h = new URL(url).hostname.replace(/^www\./, ""); } catch {}
  return `<img class="${cls}" src="/ikony/${encodeURIComponent(h)}.png" alt="" loading="lazy" onerror="this.remove()">`; };
/*__SPRING__*/
/*__MOTYW__*/
addEventListener("DOMContentLoaded", async () => {
  const {W, LINE, KIND, SIGNS, H, drawnOf, fd, isDate, longDate, statusTxt, posterHead, bboxOf, addLines, fitOs, nameplateFont} = window.InfoWidgets;
  const TY = {z: "Zamknięte", u: "Zwężenia i zakazy", i: "Inne prace", k: "Zakończone"}, TIC = {z: {ic: "block"}, u: {ic: "warning"}, i: {ic: "construction"}, k: {ic: "check_circle"}};
  const $ = s => document.querySelector(s), ROOT = "/informacje/", HOME = ROOT + "utrudnienia/", web = location.protocol.startsWith("http"), body = document.body;
  document.fonts?.load('20px "Material Symbols Rounded"').finally(() => document.documentElement.classList.add("icons"));
  let data; try { data = await (await fetch(body.dataset.json)).json(); } catch { return; }  // the text list stays
  const SHOWN = [...data.items, ...data.done], old = window.INFO_REC;  // a work no longer listed comes with its own page
  const ALL = old && !SHOWN.some(i => i.id === old.id) ? [...SHOWN, old] : SHOWN, BY = Object.fromEntries(ALL.map(i => [i.id, i]));
  // the worst of what changed says what kind it is
  const has = (it, ...l) => (it.changes || []).find(c => l.includes(KIND[c.k]?.line)), kind = it => it.status === "zakonczone" ? "k" : has(it, "closed") ? "z" : has(it, "restr", "detour") ? "u" : "i";
  const on = new Set(["z", "u", "i"]);  // the kinds shown: a click switches its own one, nothing else; the finished ones wait switched off (owner, 29.12.2026)
  let map = null, sel = "", from = null;
  const phone = () => innerWidth <= 800, still = matchMedia("(prefers-reduced-motion: reduce)");

  const CONE = `<svg class="cone" viewBox="0 0 64 80" aria-hidden="true"><path d="M6 78h52l-7-9H13z" fill="#3b3f45"/><path d="M15 69 28 6h8l13 63z" fill="#f36f21"/><path d="M20 46h24l-2.4-11H22.4zM24.6 24h14.8l-1.7-8H26.3z" fill="#fff"/></svg>`;
  const sign = it => { const t = kind(it), k = t === "k" ? "good" : t === "i" ? "" : (t === "z" ? has(it, "closed") : has(it, "restr", "detour")).k;
    return `<span class="zn">${SIGNS[k] ? `<svg class="rs" viewBox="0 0 40 40" aria-hidden="true">${SIGNS[k]}</svg>` : k ? `<span class="rs rsq"><span class="ms">${KIND[k].ic}</span></span>` : CONE}</span>`; };
  const when = it => isDate(it.to) ? (it.status === "konczy" ? "plan: " : it.status === "zakonczone" ? "" : "do ") + fd(it.to, true) : it.status === "planowane" && isDate(it.from) ? "od " + fd(it.from, true) : "";
  const row = it => { const [st, sl] = statusTxt(it);
    return `<a class="cp-row t-${kind(it)}${it.id === sel ? " on" : ""}" href="${ROOT}${it.slug}/" data-id="${H(it.id)}">${sign(it)}<span><b>${H(it.title)}</b><small class="w">${H(it.short || it.place)}</small><small><em class="cp-st${st === "done" || st === "konczy" ? " g" : st === "trwa" ? "" : " p"}">${H(sl)}</em> ${H(when(it))}</small></span></a>`; };
  // the search: every word typed, anywhere in what the work is known by, with or without Polish letters
  const bare = s => s.toLowerCase().replace(/ł/g, "l").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const TXT = new Map(SHOWN.map(i => [i, bare([i.title, "ul. " + i.place, i.short, i.town, i.what, ...(i.aka || []), ...(i.changes || []).map(c => c.w + " " + c.d), ...(i.bus?.lines || []).map(l => "linia " + l), ...(i.bus?.closed_stops || []), TY[kind(i)], statusTxt(i)[1]].filter(Boolean).join(" "))]));
  let q = []; const hit = i => q.every(w => TXT.get(i).includes(w)), listed = () => SHOWN.filter(i => on.has(kind(i)) && hit(i));
  // on the map: what the list has, and the open work whatever it is; a finished one draws its streets only when open
  const mapped = () => { const l = listed(); return sel && !l.includes(BY[sel]) ? [...l, BY[sel]] : l; };
  function sift() {
    if (!map?.getLayer("ut-p")) return;
    const l = mapped(); addLines(map, l.filter(i => kind(i) !== "k" || i.id === sel), "ut", "ut-p");
    map.setFilter("ut-p", ["in", ["get", "id"], ["literal", l.map(i => i.id)]]); map.setFilter("ut-n", ["in", ["get", "id"], ["literal", l.map(i => i.id)]]); map.setFilter("ut-s", ["==", ["get", "id"], sel]);
  }
  const again = () => { draw(); if (phone() && main.classList.contains("li")) { left = 0; if (scrollY > listTop()) scrollTo(0, listTop()); } };  // other works: from the list's first one
  function draw() {
    $(".cp-fil").innerHTML = Object.entries(TY).map(([k, v]) => `<button class="t-${k}" data-f="${k}" aria-pressed="${on.has(k)}"><i></i><span class="ms">${TIC[k].ic}</span><span class="l">${v.replace(" i ", " i\u00a0")}</span> <b>${SHOWN.filter(i => kind(i) === k && hit(i)).length}</b></button>`).join("");
    const G = {"Tarnów": [], "Okolice": [], "Wkrótce": [], "Zakończone": []};
    for (const i of listed()) G[i.status === "zakonczone" ? "Zakończone" : i.status === "planowane" ? "Wkrótce" : (i.town || "Tarnów") === "Tarnów" ? "Tarnów" : "Okolice"].push(i);
    const some = Object.entries(G).filter(([, l]) => l.length);
    $(".cp-list").innerHTML = some.map(([n, l]) => `<h3 class="cp-y">${n}</h3>${l.map(row).join("")}`).join("")
      + (some.length ? "" : `<p class="cp-none" role="status">${!SHOWN.length || !q.length && on.size === 3 && !on.has("k") ? "Teraz nie znamy żadnych utrudnień." : on.size ? `Nic nie znaleziono.${on.size < 4 ? " Szukasz tylko w wybranych rodzajach." : ""}` : "Wszystkie rodzaje są wyłączone. Włącz któryś powyżej."}</p>`)
      + `<p class="cp-src">Według komunikatów zarządców dróg i lokalnych mediów, stan na ${longDate(data.updated.slice(0, 10))}. Źródła są przy każdym utrudnieniu.</p>`;
    sift();
  }

  // ---------- a work ----------
  const detail = it => `<button class="closex sl" data-close aria-label="Zamknij"><span class="ms">close</span></button>
    <div class="isheet">${posterHead(it)}<div class="ibody">${["termin", "zmiany", "os", "komunikacja", "kronika", "tablica"].map(k => W[k](it)).join("")}</div></div>
    <div class="actions keys"><button class="key" data-copy><span class="ms">link</span>Kopiuj link</button>${it.official ? `<a class="key pri" href="${H(it.official.url)}" target="_blank" rel="noopener"><span class="ms">open_in_new</span>Komunikat ${H(it.official.name || "")}</a>` : ""}</div>`;
  const mark = () => { document.querySelectorAll(".cp-row").forEach(e => e.classList.toggle("on", e.dataset.id === sel)); sift(); };
  function show(id, push = true) {
    const it = BY[id]; if (!it) return;
    if (!sel) from = document.activeElement;
    sel = id; nameplateFont(); dlg.className = "t-" + kind(it); dlg.innerHTML = detail(it); dlg.hidden = false; fitOs(dlg); dlg.focus({preventScroll: true}); mark();
    if (push && web) history.pushState({id}, "", ROOT + it.slug + "/");
    document.title = it.title + " · utrudnienia w ruchu · " + (it.town || "Tarnów");
    frame(); fly(it);
  }
  const frame = () => { if (phone()) map?.resize(); };  // a phone: the open work's map is at the top of the screen
  const fly = it => { const b = bboxOf([it]); if (b) map?.fitBounds(b, {padding: phone() ? 34 : 90, maxZoom: 15.8, duration: still.matches ? 0 : 900}); };
  function hide(push = true) {
    if (!sel) return;
    const id = sel; sel = ""; dlg.hidden = true; dlg.innerHTML = ""; mark(); frame(); document.title = "Utrudnienia w ruchu w Tarnowie i okolicy na mapie";
    if (push && web) history.pushState({}, "", HOME);
    (from?.isConnected ? from : document.querySelector(`.cp-row[data-id="${id}"]`))?.focus({preventScroll: true});
  }
  const box = $("#cpQ");
  box.addEventListener("input", () => { q = bare(box.value).split(/\s+/).filter(Boolean); again(); });
  box.addEventListener("keydown", e => { if (e.key === "Enter") box.blur(); else if (e.key === "Escape" && box.value) { e.stopPropagation(); box.value = ""; box.dispatchEvent(new Event("input")); } });
  addEventListener("popstate", () => { const it = ALL.find(i => location.pathname === ROOT + i.slug + "/"); it ? show(it.id, false) : hide(false); });
  addEventListener("keydown", e => { if (e.key === "Escape") hide(); });
  // a phone: a tap on the dimmed page closes the work, and does nothing else; the map above it still works
  document.addEventListener("click", e => { if (sel && phone() && !dlg.contains(e.target) && !$("#cpMap").contains(e.target)) { e.preventDefault(); e.stopPropagation(); hide(); } }, true);
  document.addEventListener("click", e => {
    const f = e.target.closest("[data-f]"), r = e.target.closest(".cp-row");
    if (f) { const k = f.dataset.f; on.has(k) ? on.delete(k) : on.add(k); again(); }
    else if (r && !(e.ctrlKey || e.metaKey || e.shiftKey || e.button)) { e.preventDefault(); show(r.dataset.id); }
    else if (e.target.closest("[data-close]")) hide();
    else if (e.target.closest("[data-copy]")) navigator.clipboard?.writeText(new URL(ROOT + BY[sel].slug + "/", location.href).href).then(() => { const t = $("#toast"); t.textContent = "Skopiowano link"; t.classList.add("show"); setTimeout(() => t.classList.remove("show"), 2200); });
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
  const first = BY[body.dataset.open]; if (first) show(first.id, false);

  // ---------- the map ----------
  if (!window.maplibregl) return;
  const near = SHOWN.filter(i => kind(i) !== "k" && (i.town || "Tarnów") === "Tarnów");  // opened on Tarnów; what is further is a tap away in the list
  map = window.cpMap = new maplibregl.Map({container: "cpMap", style: pageTheme.style(), attributionControl: {compact: true}, cooperativeGestures: false,
    ...(bboxOf(first ? [first] : near) ? {bounds: bboxOf(first ? [first] : near), fitBoundsOptions: {padding: phone() ? 34 : 90, maxZoom: first ? 15.8 : 14}} : {center: [20.975, 50.018], zoom: phone() ? 11.6 : 12.6})});
  map.addControl(new maplibregl.NavigationControl({showCompass: false}), "bottom-right");
  const used = new Set(SHOWN.filter(i => kind(i) !== "k").flatMap(i => drawnOf(i).filter(c => c.lines?.length).map(c => KIND[c.k]?.line || "restr")));
  $("#cpMap").insertAdjacentHTML("beforeend", `<div class="ulegend">${Object.entries(LINE).filter(([k]) => used.has(k)).map(([, l]) => `<span><i style="--l:${l.c}"${l.dash ? ' class="d"' : ""}></i>${l.lab}</span>`).join("")}</div>`);
  if (sel) frame();
  pageTheme.follow(map);
  map.on("style.load", () => {  // again after each change of the theme
    const DARK = pageTheme.dark();
    if (map.getLayer("poi_transit")) map.setLayoutProperty("poi_transit", "visibility", "none");
    if (!DARK) for (const [id, p] of Object.entries(SPRING)) if (map.getLayer(id)) for (const [k, v] of Object.entries(p)) map.setPaintProperty(id, k, v);
    const css = getComputedStyle(body), col = ["match", ["get", "t"], ...["z", "u", "i"].flatMap(k => [k, css.getPropertyValue("--" + k).trim()]), css.getPropertyValue("--k").trim()];
    map.addSource("ut-c", {type: "geojson", data: {type: "FeatureCollection", features: ALL.filter(i => i.marker?.at).map(i => ({type: "Feature", properties: {id: i.id, t: kind(i), n: i.title}, geometry: {type: "Point", coordinates: i.marker.at}}))}});
    map.addLayer({id: "ut-s", type: "circle", source: "ut-c", filter: ["==", ["get", "id"], sel], paint: {"circle-radius": 15, "circle-color": DARK ? "#fff" : "#1c1b1a"}});
    map.addLayer({id: "ut-p", type: "circle", source: "ut-c", paint: {"circle-color": col, "circle-radius": 8.5, "circle-stroke-color": "#fff", "circle-stroke-width": 2.5, "circle-opacity": ["case", ["==", ["get", "t"], "k"], .6, 1]}});
    map.addLayer({id: "ut-n", type: "symbol", source: "ut-c", minzoom: 12.8, layout: {"text-field": ["get", "n"], "text-font": ["Noto Sans Bold"], "text-size": 13, "text-anchor": "top", "text-offset": [0, 1.1], "text-max-width": 11},
      paint: {"text-color": "#1c1b1a", "text-halo-color": "#fff", "text-halo-width": 2}});
    sift();
  });
  const L = () => ["ut-p", "ut-n", "ut-line", "ut-dash", "ut-good"].filter(l => map.getLayer(l));
  const under = p => { for (const l of L()) { const [f] = map.queryRenderedFeatures([[p.x - 6, p.y - 6], [p.x + 6, p.y + 6]], {layers: [l]}); if (f) return f.properties.id; } };  // one work a click: a dot before a street
  map.on("mousemove", e => { map.getCanvas().style.cursor = under(e.point) ? "pointer" : ""; });
  map.on("click", e => { const id = under(e.point); if (id) show(id); });
});
