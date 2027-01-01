// The page of one matter (/sprawy/, rada/strony_spraw.py): the theme's button and the map with its places. Everything else is in the page.
document.fonts?.load('20px "Material Symbols Rounded"').finally(() => document.documentElement.classList.add("icons"));
/*__MOTYW__*/
/*__SPRING__*/
(() => {
  const el = document.getElementById("sp-m");
  if (!el || !window.maplibregl) return;
  const at = JSON.parse(el.dataset.at || "[]"), lines = JSON.parse(el.dataset.li || "[]"), all = at.concat(...lines), pin = `<svg viewBox="0 0 40 52"><path d="M20 51C8 34 2 27 2 19a18 18 0 0 1 36 0c0 8-6 15-18 32z" fill="${el.dataset.h}" stroke="#fff" stroke-width="3"/><circle cx="20" cy="19" r="7" fill="#fff"/></svg>`;
  const map = new maplibregl.Map({container: el, style: pageTheme.style(), center: all[0], zoom: 14.2, attributionControl: {compact: true}, cooperativeGestures: innerWidth <= 900, locale: pageTheme.words});
  map.addControl(new maplibregl.NavigationControl({showCompass: false}), "bottom-right");
  map.on("load", () => el.querySelector(".maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show"));
  map.on("style.load", () => {
    for (const l of map.getStyle().layers) if (/^poi/.test(l.id)) map.setLayoutProperty(l.id, "visibility", "none");
    if (!pageTheme.dark()) for (const [id, p] of Object.entries(SPRING)) if (map.getLayer(id)) for (const [k, v] of Object.entries(p)) map.setPaintProperty(id, k, v);
    if (lines.length) {  // a question about a whole street: the street itself, not a pin somewhere on it
      map.addSource("ul", {type: "geojson", data: {type: "Feature", properties: {}, geometry: {type: "MultiLineString", coordinates: lines}}});
      for (const [id, color, width] of [["ul-o", pageTheme.dark() ? el.dataset.h : "#fff", 10], ["ul-l", pageTheme.dark() ? "#fff" : el.dataset.h, 6]]) map.addLayer({id, type: "line", source: "ul", layout: {"line-cap": "round", "line-join": "round"}, paint: {"line-color": color, "line-width": width}});
    }
  });
  for (const p of at) {
    const e = document.createElement("div");
    e.className = "sp-znk"; e.innerHTML = pin;
    new maplibregl.Marker({element: e, anchor: "bottom"}).setLngLat(p).addTo(map);
  }
  if (all.length > 1) map.fitBounds(all.reduce((b, p) => b.extend(p), new maplibregl.LngLatBounds(all[0], all[0])), {padding: lines.length ? 24 : 44, maxZoom: 15, duration: 0});
})();
