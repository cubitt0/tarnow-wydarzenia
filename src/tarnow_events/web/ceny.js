"use strict";
/* /ceny-mieszkan/ (ceny.py): two tabs beside a map. 1: the estates from the cheapest, one of them open, how prices changed;
   2: every flat for the reader's sum or less, for sale now (the developers' lists) or sold in the last twelve months. */
/*__SPRING__*/
/*__MOTYW__*/
document.fonts?.load('20px "Material Symbols Rounded"').finally(() => document.documentElement.classList.add("icons"));
fetch(document.body.dataset.json).then(r => r.json()).then(DANE => {
  const $ = (s, r = document) => r.querySelector(s), body = document.body, U = new URLSearchParams(location.search), phone = () => innerWidth <= 800;
  const nf = n => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0"), zl = n => nf(n) + "\u00a0zł", H = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]);
  const form = (n, a, b, c) => n === 1 ? a : n % 10 > 1 && n % 10 < 5 && !(n % 100 > 11 && n % 100 < 15) ? b : c, pl = (n, ...f) => nf(n) + "\u00a0" + form(n, ...f);
  const spr = n => pl(n, "sprzedaż", "sprzedaże", "sprzedaży"), fl = n => pl(n, "mieszkanie", "mieszkania", "mieszkań");
  const favHTML = url => { let h = ""; try { h = new URL(url).hostname.replace(/^www\./, ""); } catch {} return h && `<img class="fav" src="/ikony/${encodeURIComponent(h)}.png" alt="" loading="lazy" onerror="this.remove()">`; };
  const away = url => /^https?:/.test(url) ? ' target="_blank" rel="noopener"' : "";  // a link that leaves the site
  const {city, est, blocks, near, off, proj} = DANE, E = Object.fromEntries(est.map(e => [e.n, e])), KIND = ["używane", "nowe"], SIZE = ["do 40 m²", "40–55 m²", "55–70 m²", "ponad 70 m²"];
  // the dates: the register's last twelve months
  const MN = "styczeń luty marzec kwiecień maj czerwiec lipiec sierpień wrzesień październik listopad grudzień".split(" "), MG = "stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia".split(" ");
  const mon = d => +d.slice(5, 7) - 1, yr = d => d.slice(0, 4), day = d => `${+d.slice(8)} ${MG[mon(d)]} ${yr(d)}`, LAST = +yr(DANE.do);
  const OKRES = `od ${MG[mon(DANE.od)]} ${yr(DANE.od)} do ${MG[mon(DANE.do)]} ${yr(DANE.do)}`, DO = MG[mon(DANE.do)], span = y => `${MN[mon(DANE.od)]} ${y - LAST + +yr(DANE.od)} – ${MN[mon(DANE.do)]} ${y}`;
  let R = [], ORANGE = ""; const colours = () => { const css = getComputedStyle(body), c = k => css.getPropertyValue(k).trim(); R = [1, 2, 3, 4, 5].map(i => c("--r" + i)); ORANGE = c("--no"); }; colours();
  let nowe = 0, sel = null, map = null, pop = null;
  const SRC = `<p class="cm-src">Ceny pochodzą z aktów notarialnych zapisanych w państwowym <a href="https://www.geoportal.gov.pl/pl/dane/rejestr-cen-nieruchomosci-rcn/" target="_blank" rel="noopener">${favHTML("https://geoportal.gov.pl")}Rejestrze Cen Nieruchomości</a>. Liczymy całe mieszkania sprzedane na wolnym rynku, bez garaży, udziałów i mieszkań z bonifikatą. Cena na osiedlu to cena środkowa z ostatnich dwunastu miesięcy rejestru: połowa mieszkań kosztowała więcej, połowa mniej. Podajemy ją od 15 sprzedaży. Najnowsza sprzedaż w rejestrze jest z ${day(DANE.do)}. Rejestr nie pokazuje mieszkań sprzedanych jako spółdzielcze własnościowe prawo do lokalu. Granice osiedli: © OpenStreetMap.</p>`;

  // ---------- a chart: price by year, new and second-hand ----------
  function chart(box, S, h = 210) {
    const w = box.clientWidth, L = 50, Rr = w < 460 ? 62 : 84, T = 14, B = 26, ys = S.map(s => s.y), all = ys.flat(); if (!all.length || !w) { box.innerHTML = ""; return; }
    const x0 = Math.min(...all.map(p => p[0])), x1 = LAST, top = Math.ceil(Math.max(...all.map(p => p[1])) / 2000) * 2000, X = y => L + (w - L - Rr) * (y - x0) / (x1 - x0 || 1), Y = v => T + (h - T - B) * (1 - v / top), c = ["var(--uz)", "var(--no)"];
    let g = ""; for (let v = 0; v <= top; v += top > 6000 ? 2000 : 1000) g += `<line class="g" x1="${L}" x2="${w - Rr}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${nf(v)}</text>`;
    const step = w < 460 ? 3 : w < 700 ? 2 : 1; for (let y = x1; y >= x0; y -= step) g += `<text x="${X(y)}" y="${h - 6}" text-anchor="middle">${y}</text>`;
    const ends = ys.map((p, i) => p.length && {i, p: p.at(-1), y: Y(p.at(-1)[1])}).filter(Boolean).sort((a, b) => a.y - b.y); if (ends[1] && ends[1].y - ends[0].y < 18) { const m = (ends[0].y + ends[1].y) / 2; ends[0].t = m - 9; ends[1].t = m + 9; }
    g += ys.map((p, i) => p.length > 1 ? `<path class="l" stroke="${c[i]}" d="M${p.map(q => X(q[0]).toFixed(1) + " " + Y(q[1]).toFixed(1)).join("L")}"/>` : "").join("") + ends.map(e => `<circle class="d" r="5" cx="${X(e.p[0])}" cy="${e.y}" fill="${c[e.i]}"/><text class="v" x="${X(e.p[0]) + 11}" y="${(e.t ?? e.y) + 5}">${nf(e.p[1])}</text>`).join("");
    box.innerHTML = `<div class="cw-k"><span><i></i>używane</span><span><i class="no"></i>nowe</span><span class="k12">rok = 12 miesięcy do ${DO}</span></div><div class="cw"><svg height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Cena za metr rok po roku">${g}<line class="x" y1="${T}" y2="${h - B}" visibility="hidden"/></svg><div class="tip" hidden></div></div>
      <details class="cm-d"><summary>Pokaż w tabeli</summary><table class="cm-t"><tr><th>Dwanaście miesięcy</th><th>Używane</th><th>Nowe</th></tr>${[...new Set(all.map(p => p[0]))].sort((a, b) => b - a).map(y => `<tr><td>${span(y)}</td>${ys.map(p => { const q = p.find(q => q[0] === y); return `<td>${q ? zl(q[1]) : "–"}</td>`; }).join("")}</tr>`).join("")}</table></details>`;
    const ch = $(".cw", box), tip = $(".tip", box), ln = $(".x", box);
    ch.onpointermove = e => { const r = ch.getBoundingClientRect(), y = Math.max(x0, Math.min(x1, Math.round(x0 + (e.clientX - r.left - L) / (w - L - Rr) * (x1 - x0)))), rows = ys.map((p, i) => [i, p.find(q => q[0] === y)]).filter(q => q[1]); if (!rows.length) return;
      ln.setAttribute("x1", X(y)); ln.setAttribute("x2", X(y)); ln.setAttribute("visibility", "visible"); tip.hidden = false; tip.innerHTML = `<b>${span(y)}</b>` + rows.map(([i, q]) => `${KIND[i]}: ${zl(q[1])} (${q[2]})`).join("<br>"); tip.style.left = Math.min(Math.max(0, X(y) + 12), w - tip.offsetWidth) + "px"; };
    ch.onpointerleave = () => { tip.hidden = true; ln.setAttribute("visibility", "hidden"); };
  }

  // ---------- the map: estates coloured by a value, above them the blocks or the developers' projects ----------
  const PRICE = [5500, 6500, 7500, 8500], MANY = [10, 25, 50, 100], step = (v, T) => R[T.filter(t => v >= t).length], price = e => e.st[nowe].m;
  let val = price, lab = zl, T = PRICE;
  const legend = (t, T) => `<div class="cm-leg">${t}<div>${R.map((c, i) => `<span style="--b:${c}">${i ? nf(T[i - 1]) : "mniej"}</span>`).join("")}</div></div>`;
  const fc = f => ({type: "FeatureCollection", features: f}), point = (at, properties) => ({type: "Feature", properties, geometry: {type: "Point", coordinates: at}});
  const areas = () => fc(est.map(e => { const v = val(e); return {type: "Feature", properties: {n: e.n, c: v ? step(v, T) : "transparent", on: e.n === sel}, geometry: {type: "MultiPolygon", coordinates: e.g.map(r => [r])}}; }));
  const names = () => fc(est.map(e => { const v = val(e); return point(e.at, {n: e.n, t: e.n + (v ? "\n" + lab(v) : ""), p: v ? 0 : 1}); }));
  const onMap = () => tab === 2 && teraz, dots = () => { if (tab === 1) return fc(blocks.filter(b => b.w === nowe).map(b => point(b.at, {a: b.a, o: b.o, c: step(b.m, T), r: Math.min(13, 5 + Math.sqrt(b.n))}))); if (!teraz) return fc([]);
    const c = {}; for (const s of inB()) c[s[2]] = (c[s[2]] || 0) + 1; return fc(Object.entries(c).map(([i, n]) => point(proj[i].at, {i: +i, c: ORANGE, r: Math.min(15, 7 + Math.sqrt(n) / 1.4)}))); };
  const redraw = () => { if (!map?.getLayer("e-n")) return; map.getSource("e").setData(areas()); map.getSource("n").setData(names()); map.getSource("b").setData(dots()); map.setLayerZoomRange("b-p", onMap() ? 0 : 12.9, 24); };
  const CITY = [[20.89, 49.982], [21.05, 50.052]];
  function openMap() {
    if (!window.maplibregl) return;
    map = window.MAPA = new maplibregl.Map({container: "cpMap", style: pageTheme.style(), bounds: CITY, fitBoundsOptions: {padding: phone() ? 8 : 30}, attributionControl: {compact: true}, cooperativeGestures: phone(), locale: pageTheme.words});
    map.addControl(new maplibregl.NavigationControl({showCompass: false}), "bottom-right");
    map.on("style.load", () => { const D = pageTheme.dark(), ink = D ? "#fff" : "#1c1b1a", halo = D ? "#1c1b1a" : "#fff";
      for (const l of map.getStyle().layers) if (l.type === "symbol") map.setLayoutProperty(l.id, "visibility", /road|highway|street/.test(l.id) ? "visible" : "none");
      if (!D) for (const [id, p] of Object.entries(SPRING)) if (map.getLayer(id)) for (const [k, v] of Object.entries(p)) map.setPaintProperty(id, k, v);
      map.addSource("e", {type: "geojson", data: areas()}); map.addSource("n", {type: "geojson", data: names()}); map.addSource("b", {type: "geojson", data: dots()});
      map.addLayer({id: "e-f", type: "fill", source: "e", paint: {"fill-color": ["get", "c"], "fill-opacity": ["interpolate", ["linear"], ["zoom"], 12.6, .88, 14.2, .2]}});
      map.addLayer({id: "e-l", type: "line", source: "e", paint: {"line-color": D ? "#1c1b1a" : "#fff", "line-width": 2}}); map.addLayer({id: "e-s", type: "line", source: "e", filter: ["get", "on"], paint: {"line-color": ink, "line-width": 4}});
      map.addLayer({id: "b-p", type: "circle", source: "b", minzoom: onMap() ? 0 : 12.9, paint: {"circle-color": ["get", "c"], "circle-radius": ["get", "r"], "circle-stroke-color": halo, "circle-stroke-width": 2}});
      map.addLayer({id: "e-n", type: "symbol", source: "n", maxzoom: 14.6, layout: {"text-field": ["get", "t"], "text-font": ["Noto Sans Bold"], "text-size": phone() ? 11.5 : 14, "text-max-width": 9, "symbol-sort-key": ["get", "p"], "text-padding": 1, "text-variable-anchor": ["center", "top", "bottom", "left", "right"]}, paint: {"text-color": ink, "text-halo-color": halo, "text-halo-width": 2}}); });
    pageTheme.follow(map);
    for (const l of ["e-f", "b-p"]) { map.on("mousemove", l, () => map.getCanvas().style.cursor = "pointer"); map.on("mouseleave", l, () => map.getCanvas().style.cursor = ""); }
    map.on("click", e => { if (!map.getLayer("b-p")) return; const b = map.queryRenderedFeatures(e.point, {layers: ["b-p"]})[0]?.properties; if (b?.i !== undefined) return project(proj[b.i]); if (b) return block(blocks.find(x => x.a === b.a && x.o === b.o));
      const f = map.queryRenderedFeatures(e.point, {layers: ["e-f"]})[0]; if (f) pick(f.properties.n); });
  }
  const popup = (at, html) => { pop?.remove(); if (map) pop = new maplibregl.Popup({closeButton: true, maxWidth: "260px"}).setLngLat(at).setHTML(html).addTo(map); };
  const block = b => { const o = E[b.o].st[b.w], d = o.m ? Math.round((b.m - o.m) / 100) * 100 : 0; popup(b.at, `<b>${H(b.a)}</b>środkowa cena ${zl(b.m)} za m²<br>${spr(b.n)}, ${KIND[b.w]}<br>${o.m ? d ? `o ${zl(Math.abs(d))} ${d > 0 ? "więcej" : "mniej"} niż na osiedlu` : "tyle co na osiedlu" : ""}`); };
  const project = p => popup(p.at, `<b>${H(p.n)}</b>${fl(p.k)} na sprzedaż<br>od ${zl(p.min)}${p.w ? `<br><a href="${H(p.w)}"${away(p.w)}>${away(p.w) ? favHTML(p.w) + "Strona dewelopera" : "Zobacz inwestycję"}</a>` : ""}`);
  const goTo = e => { const p = e.g.flat(), x = p.map(q => q[0]), y = p.map(q => q[1]); map?.fitBounds([[Math.min(...x), Math.min(...y)], [Math.max(...x), Math.max(...y)]], {padding: phone() ? 24 : 50, maxZoom: 14.6}); };
  const whole = () => map?.fitBounds(CITY, {padding: phone() ? 8 : 30});

  // ---------- the search: estates at once, the city's addresses once the field is used ----------
  const bare = s => s.toLowerCase().replace(/ł/g, "l").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const KEYS = est.map(e => ({t: e.n, s: "osiedle", e: e.n, k: bare(e.n)})); let asked = null;
  const addresses = () => asked ||= fetch(body.dataset.adr).then(r => r.json()).then(a => { for (const [t, v] of Object.entries(a)) KEYS.push({t, s: est[v[2]].n, at: v.slice(0, 2), e: est[v[2]].n, k: bare(t)}); }).catch(() => { asked = null; });
  const field = `<div class="cm-hit"><label class="cp-q"><span class="ms">search</span><input id="q" type="search" placeholder="Szukaj: Mościce, Lelewela 5…" aria-label="Adres albo osiedle" autocomplete="off"></label><ul class="cm-sug"></ul></div>`;
  function search(take) { const i = $("#q"), u = $(".cm-sug"); let got = [];
    const suggest = () => { const w = bare(i.value.trim()).split(/\s+/); got = w[0].length < 2 ? [] : KEYS.filter(k => w.every(x => (" " + k.k).includes(" " + x))).sort((a, b) => !!a.at - !!b.at || a.t.localeCompare(b.t, "pl", {numeric: true})).slice(0, 6);
      u.innerHTML = got.map((k, n) => `<li><button type="button" data-i="${n}">${H(k.t)}<small>${H(k.s)}</small></button></li>`).join(""); };
    const choose = k => { i.value = k.t; u.innerHTML = ""; take(k); };
    i.onfocus = addresses; i.oninput = () => { suggest(); addresses().then(() => i.isConnected && i.value && suggest()); };
    u.onclick = e => { const b = e.target.closest("button"); if (b) choose(got[b.dataset.i]); }; i.onkeydown = e => { if (e.key === "Enter" && got[0]) choose(got[0]); }; }

  // ---------- one estate ----------
  const estate = e => { const s = e.st[nowe], o = blocks.filter(b => b.o === e.n && b.w === nowe).sort((a, b) => b.n - a.n).slice(0, 5);
    return [`<button class="cm-back" type="button"><span class="ms">arrow_back</span>Wszystkie osiedla</button><h2 class="es">${H(e.n)}</h2>${market()}${s.m ? `<p class="cm-big">${zl(s.m)}<small>za m²</small></p><p class="cm-sub">Połowa mieszkań kosztowała od ${zl(s.q[0])} do ${zl(s.q[1])} za m². ${spr(s.n)} w rok.</p>` : `<p class="cm-sub">${s.n ? `Tylko ${spr(s.n)} w rok, za mało, żeby podać cenę.` : "W ostatnim roku nic tu nie sprzedano."}</p>`}`,
      `<h2 class="cm-hh">Cena za metr rok po roku</h2><div id="chart"></div>${s.m ? `<h2 class="cm-hh">Ile płacono za całe mieszkanie</h2><table class="cm-t"><tr><th>Wielkość</th><th>Cena środkowa</th><th>Sprzedaży</th></tr>${s.s.map((x, i) => `<tr><td>${SIZE[i]}</td><td>${x[1] ? zl(x[1]) : "za mało danych"}</td><td>${x[0]}</td></tr>`).join("")}</table>` : ""}
      ${o.length ? `<h2 class="cm-hh">Bloki, w których sprzedano najwięcej</h2>${o.map(b => `<button class="cm-row" type="button" data-b="${blocks.indexOf(b)}"><b>${H(b.a)}</b><strong>${zl(b.m)}</strong><small>${spr(b.n)}</small></button>`).join("")}` : ""}${e.b.length ? `<h2 class="cm-hh">Co się tu buduje</h2>${e.b.map(b => `<a class="cm-a" href="/co-tu-powstaje/${H(b.id)}/"><span class="ms">construction</span>${H(b.t)}<span class="ms">chevron_right</span></a>`).join("")}` : ""}`]; };

  // ---------- the reader's sum ----------
  const OD = 100, DOT = 1000, CO = 25; let tab = U.get("kwota") || U.get("t") === "2" ? 2 : 1, bud = +(U.get("kwota") || "").replace(/\D/g, "").slice(0, 7) || 400000, ryn = -1, ile = 20, teraz = true, drop = false;
  // for sale: [price, m², project, the price before]; sold: [price, m², estate, street, month, new, a metre's price]
  const eOf = s => teraz ? proj[s[2]].e : s[2], pool = () => teraz ? off.filter(s => !drop || s[3] > s[0]) : near.filter(s => ryn < 0 || s[5] === ryn), here = () => pool().filter(s => !sel || est[eOf(s)].n === sel);
  const inB = () => pool().filter(s => s[0] <= bud), mine = () => here().filter(s => s[0] <= bud).sort((a, b) => b[0] - a[0] || (teraz ? b[1] - a[1] : a[4] < b[4] ? 1 : -1));
  $("#kw").innerHTML = `<div class="kw kw1"><label for="kwI">Ile chcesz wydać na mieszkanie?</label><div class="kw-f"><input id="kwI" inputmode="numeric" autocomplete="off"><span class="kw-mia"></span><b>zł</b></div><div class="kw-g"><div class="kw-b"></div><div class="kw-b on"></div><input id="kwS" type="range" min="${OD}" max="${DOT}" step="10" aria-label="Kwota w tysiącach złotych"></div><div class="kw-o2"><span>${OD} tys. zł</span><span>1 mln zł</span></div></div>`;
  const bars = () => { const n = Array((DOT - OD) / CO).fill(0); for (const s of here()) n[Math.max(0, Math.min(n.length - 1, Math.floor((s[0] / 1000 - OD) / CO)))]++; const mx = Math.max(...n, 1), h = n.map(v => `<i style="height:${v ? Math.max(4, v / mx * 100).toFixed(1) : 0}%"></i>`).join("");
    $(".kw").style.setProperty("--c", teraz || ryn === 1 ? "var(--no)" : ryn === 0 ? "var(--uz)" : "var(--on-surface)"); document.querySelectorAll(".kw-b").forEach(b => { b.innerHTML = h; }); $(".kw-b.on").style.clipPath = `inset(0 ${(100 - Math.max(0, Math.min(100, (bud / 1000 - OD) / (DOT - OD) * 100))).toFixed(2)}% 0 0)`; };
  const sum = () => { const I = $("#kwI"), m = $(".kw-mia"); if (document.activeElement !== I) I.value = nf(bud); m.textContent = I.value || "0"; I.style.width = m.offsetWidth + 4 + "px"; const S = $("#kwS"); S.value = bud / 1000; S.setAttribute("aria-valuetext", zl(bud)); bars(); };
  document.fonts?.ready.then(() => tab === 2 && sum());

  // ---------- the lists ----------
  const choice = (a, L, on) => `<div class="cm-seg" role="group" aria-label="${a}">${L.map(([k, v, n]) => `<button type="button" data-${k}="${v}" aria-pressed="${on === v}">${n}</button>`).join("")}</div>`;
  const market = () => choice("Rynek", [["n", 0, "<i></i>Używane"], ["n", 1, '<i class="no"></i>Nowe']], nowe);
  const chips = () => teraz ? off.some(s => s[3] > s[0]) || drop ? `<button type="button" class="kw-c g" data-d="1" aria-pressed="${drop}"><span class="ms">trending_down</span>Deweloper obniżył cenę</button>` : "" : [[0, "Używane"], [1, "Nowe"]].map(([v, n]) => `<button type="button" class="kw-c g" data-r="${v}" aria-pressed="${ryn === v}"><i class="${v ? "no" : ""}"></i>${n}</button>`).join("");
  const m2 = a => String(Math.round(a * 10) / 10).replace(".", ","), plan = (a, c) => { const q = Math.min(60, Math.sqrt(a) * 5); return `<span class="fl" style="--c:var(--${c})">${a ? `<i style="width:${(q * 1.15).toFixed(0)}px;height:${(q / 1.15).toFixed(0)}px"></i>` : ""}</span>`; };
  const sold = s => `<li class="kf">${plan(s[1], s[5] ? "no" : "uz")}<b>${s[1]} m²</b><strong>${zl(s[0])}</strong><small>${s[3] ? H(s[3]) + ", " : ""}${H(est[s[2]].n)}<br>${s[5] ? "nowe" : "używane"}, ${MN[mon(s[4])]} ${yr(s[4])}</small><small class="r">${zl(s[6])} za m²</small></li>`;
  const offer = s => { const p = proj[s[2]], d = s[3] - s[0], t = p.w ? `a href="${H(p.w)}"${away(p.w)}` : "div"; return `<li><${t} class="kf">${plan(s[1], "no")}<b>${s[1] ? m2(s[1]) + " m²" : "Metraż u dewelopera"}</b><strong>${zl(s[0])}</strong><small>${favHTML(p.w)}<u>${H(p.n)}</u><br>${H(p.u)}, ${H(est[p.e].n)}</small><small class="r">${s[1] ? zl(s[0] / s[1]) + " za m²" : ""}${s[3] ? `<br><em class="${d > 0 ? "dn" : ""}">${d > 0 ? "obniżka" : "podwyżka"} z ${zl(s[3])}</em>` : ""}</small></${p.w ? "a" : "div"}></li>`; };
  const days = proj.map(p => p.d).sort(), LISTS = () => { const [a, b] = [days[0], days.at(-1)]; return a === b ? day(a) : a.slice(0, 7) === b.slice(0, 7) ? `${+a.slice(8)}–${day(b)}` : `${+a.slice(8)} ${MG[mon(a)]}${yr(a) === yr(b) ? "" : " " + yr(a)} – ${day(b)}`; };
  const SRCO = days.length ? `<p class="cm-src">Deweloperzy muszą codziennie publikować ceny mieszkań w <a href="https://dane.gov.pl/" target="_blank" rel="noopener">${favHTML("https://dane.gov.pl")}dane.gov.pl</a> i stąd je bierzemy. Cenniki są z ${LISTS()}. ${pl(proj.length, "inwestycja", "inwestycje", "inwestycji")} w Tarnowie, bez garaży i komórek lokatorskich. Używanych mieszkań z ogłoszeń tu nie ma. Granice osiedli: © OpenStreetMap.</p>` : "";
  const nothing = () => { const L = here(), n = near.filter(s => s[0] <= bud && (!sel || est[s[2]].n === sel)).length; if (!teraz) return `<p class="cm-none">Za tyle nic tu nie sprzedano. Zwiększ kwotę${ryn < 0 ? "" : " albo pokaż wszystkie"}.</p>`;
    return `<p class="cm-none">${L.length ? `Najtańsze ${drop ? "z obniżką" : "nowe mieszkanie"} ${sel ? "na tym osiedlu" : "w Tarnowie"} kosztuje teraz ${zl(Math.min(...L.map(s => s[0])))}.` : sel ? `Na tym osiedlu deweloperzy nic teraz nie sprzedają${drop ? " z obniżką" : ""}.` : "Nie mamy teraz aktualnych cenników deweloperów."}</p>${n ? `<button type="button" class="kw-m" data-s="0">Zobacz ${pl(n, "mieszkanie sprzedane", "mieszkania sprzedane", "mieszkań sprzedanych")} za tyle</button>` : ""}`; };
  const OLX = () => `<a class="kw-l" href="https://www.olx.pl/nieruchomosci/mieszkania/sprzedaz/tarnow/?search%5Bfilter_float_price:to%5D=${bud}" target="_blank" rel="noopener">${favHTML("https://www.olx.pl")}<span><b>Szukasz używanego?</b>Ogłoszenia do ${zl(bud)} na OLX</span><span class="ms">open_in_new</span></a>`;
  const change = (a, b) => { const d = a && b ? Math.round((a / b - 1) * 100) : 0; return Math.abs(d) < 2 ? 0 : d; }, arrow = d => `<span class="wz"><span class="ms">${d > 0 ? "trending_up" : "trending_down"}</span>${d > 0 ? "+" : "−"}${Math.abs(d)}%</span>`;
  const row = (e, v, p) => { const s = e.st[nowe], d = change(s.m, s.f); return `<button class="cm-row ro" type="button" data-e="${H(e.n)}"><b>${H(e.n)}</b><strong>${p}${zl(v)}</strong><small>${spr(s.n)}</small><small class="r">${d ? arrow(d) + " w 5 lat" : ""}</small></button>`; }, hh = (t, s) => `<h2 class="cm-hh hh">${t}<small>${s}</small></h2>`;
  const cityText = s => { const a = change(s.m, s.p), b = change(s.m, s.f), w = d => `o ${Math.abs(d)}% ${d > 0 ? "więcej" : "mniej"} niż`; return [s.p && (a ? `To ${w(a)} rok wcześniej` : "Tyle samo co rok wcześniej"), s.f && b && (s.p ? "i " : "To ") + `${w(b)} pięć lat temu`].filter(Boolean).join(" "); };

  function draw() { const hd = $("#hd"), li = $(".cp-list"), two = tab === 2; pop?.remove(); $("#kw").hidden = !two; for (const n of [1, 2]) { const b = $("#tb" + n); b.setAttribute("aria-selected", n === tab); b.tabIndex = n === tab ? 0 : -1; } hd.setAttribute("aria-labelledby", "tb" + tab);
    if (two) { const c = {}; for (const s of inB()) { const n = est[eOf(s)].n; c[n] = (c[n] || 0) + 1; } val = e => c[e.n] || 0; } else val = price; lab = two ? fl : zl; T = two ? MANY : PRICE; $("#leg").innerHTML = legend(two ? teraz ? "Mieszkań na sprzedaż" : "Sprzedanych mieszkań" : "Złotych za m²", T);
    if (two) { sum(); const L = mine(); hd.innerHTML = choice("Które mieszkania", [["s", 1, "Na sprzedaż teraz"], ["s", 0, "Sprzedane"]], +teraz);
      li.innerHTML = `<div class="kw-w"><p class="kw-n"><strong>${nf(L.length)}</strong> ${form(L.length, "mieszkanie", "mieszkania", "mieszkań")} do ${zl(bud)}</p><div class="kw-o">${sel ? `<button type="button" class="kw-c" data-x="1" aria-label="${H(sel)}: pokaż całe miasto">${H(sel)}<span class="ms">close</span></button>` : ""}${chips()}${sel ? `<button type="button" class="kw-c g" data-e="${H(sel)}">Ceny na osiedlu<span class="ms">chevron_right</span></button>` : ""}</div><p class="cm-sub">${teraz ? "Nowe, od deweloperów. Część może być już zarezerwowana." : `Kupione ${OKRES}. To nie są oferty.`}</p></div>` +
        (L.length ? `<ul class="kfs">${L.slice(0, ile).map(teraz ? offer : sold).join("")}</ul>${L.length > ile ? `<button type="button" class="kw-m" data-m="1">Pokaż więcej</button>` : ""}` : nothing()) + (teraz ? OLX() : "") + `<div class="cm-in">${teraz ? SRCO : SRC}</div>`; }
    else if (sel) { const [a, b] = estate(E[sel]); hd.innerHTML = a; li.innerHTML = `<div class="cm-in">${b}${SRC}</div>`; chart($("#chart"), E[sel].st); }
    else { const s = city[nowe], by = k => est.filter(e => e.st[nowe][k]).map(e => [e, e.st[nowe][k]]).sort((a, b) => a[1] - b[1]), A = by("m"), few = by("o"), no = est.filter(e => !e.st[nowe].m && !e.st[nowe].o).map(e => H(e.n)), t = cityText(s);
      hd.innerHTML = field + market(); search(k => { const b = blocks.find(b => b.a === k.t && b.o === k.e); if (b) nowe = b.w; pick(k.e); if (k.at) setTimeout(() => { map?.flyTo({center: b?.at || k.at, zoom: 15.4}); b ? block(b) : popup(k.at, `<b>${H(k.t)}</b>W ostatnim roku mniej niż trzy sprzedaże pod tym adresem.`); }, 700); });
      li.innerHTML = hh("Osiedla od najtańszego", "cena za m²") + `<p class="cm-sub cm-list-s">Mieszkania sprzedane ${OKRES}. Połowa kosztowała więcej, połowa mniej.</p>` + A.map(r => row(...r, "")).join("") + (few.length ? hh("Mało sprzedaży", "cena orientacyjna") + few.map(r => row(...r, "ok.\u00a0")).join("") : "") + (no.length ? `<p class="cm-none"><b>Mniej niż pięć sprzedaży:</b> ${no.join(", ")}.</p>` : "") +
        `<div class="cm-in"><h2 class="cm-hh gr">Cena za metr w całym Tarnowie</h2>${s.m ? `<p class="cm-big">${zl(s.m)}<small>za m²</small></p>` : ""}<p class="cm-sub">${nowe ? "Nowe" : "Używane"}, sprzedane w ostatnim roku.${t && ` ${t}.`}</p><div id="chart"></div>${SRC}</div>`; chart($("#chart"), city); }
    redraw(); }
  const top = () => { $(".cp-side").scrollTop = 0; if (phone() && scrollY > 200) scrollTo(0, 0); }, address = () => { try { history.replaceState(null, "", location.pathname + (tab === 2 ? "?kwota=" + bud : "")); } catch {} };
  function pick(n) { sel = tab === 2 && sel === n ? null : n; ile = 20; draw(); if (tab === 1) top(); sel ? goTo(E[sel]) : whole(); }
  const open = (n, s = null) => { tab = n; sel = s; ile = 20; draw(); address(); top(); s ? goTo(E[s]) : whole(); };
  let later = 0; const setSum = v => { bud = Math.max(0, Math.min(5e6, v)); ile = 20; draw(); clearTimeout(later); later = setTimeout(address, 400); };
  $("#kwI").oninput = e => { const n = +e.target.value.replace(/\D/g, ""); e.target.value = n ? nf(n) : ""; n ? setSum(n) : sum(); }; $("#kwI").onblur = sum; $("#kwI").onfocus = e => e.target.select(); $("#kwS").oninput = e => setSum(e.target.value * 1000);
  $(".zk").onkeydown = e => { if (/^Arrow(Left|Right)$/.test(e.key)) { open(3 - tab); $("#tb" + tab).focus(); } };
  $(".cp-side").addEventListener("click", e => { const b = e.target.closest("button"), d = b?.dataset; if (!b || b.closest(".cm-sug")) return; const again = () => { ile = 20; draw(); };
    if (d.t) { if (+d.t !== tab || sel) open(+d.t); } else if (d.s) { teraz = d.s === "1"; again(); } else if (d.d) { drop = !drop; again(); } else if (d.r) { ryn = ryn === +d.r ? -1 : +d.r; again(); } else if (d.m) { ile += 40; draw(); } else if (d.x) pick(sel); else if (d.n) { nowe = +d.n; draw(); }
    else if (d.e) tab === 2 ? open(1, d.e) : pick(d.e); else if (d.b) { const x = blocks[d.b]; map?.flyTo({center: x.at, zoom: 15.6}); block(x); } else if (b.matches(".cm-back")) pick(null); });
  let wide = innerWidth; addEventListener("resize", () => { if (innerWidth === wide) return; wide = innerWidth; if (tab === 1 && $("#chart")) chart($("#chart"), sel ? E[sel].st : city); });
  window.CENY = {DANE, pick};
  draw(); pageTheme.changed(() => { colours(); draw(); }); openMap();
}).catch(e => console.error(e));  // the text list stays
