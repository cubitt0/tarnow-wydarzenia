// The theme button of the pages with a map of their own (/co-tu-powstaje/, /wybory/…): the calendar's (applyTheme() in
// kalendarz.html), with the same stored choice. powstaje.py and wybory.py put this in the page's script.
const pageTheme = (() => {
  const T = {system: {ic: "brightness_auto", n: "systemowy"}, light: {ic: "light_mode", n: "jasny"}, dark: {ic: "dark_mode", n: "ciemny"}}, KEYS = Object.keys(T);
  const root = document.documentElement, btn = document.getElementById("theme"), sys = matchMedia("(prefers-color-scheme: dark)"), heard = [];
  let now = T[root.dataset.theme] ? root.dataset.theme : "system", timer = 0;
  const dark = () => now === "dark" || now === "system" && sys.matches;
  function apply() {
    if (now === "system") delete root.dataset.theme; else root.dataset.theme = now;
    btn.firstElementChild.textContent = T[now].ic; btn.title = "Motyw: " + T[now].n;
    document.body.classList.toggle("dk", dark());
    document.querySelector('meta[name="theme-color"]').content = getComputedStyle(root).getPropertyValue("--surface").trim();  // the body's own colour is still fading
    heard.forEach(f => f());
  }
  btn.onclick = () => {
    now = KEYS[(KEYS.indexOf(now) + 1) % 3]; try { localStorage.setItem("twc:theme", JSON.stringify(now)); } catch {}
    apply();
    const t = document.getElementById("toast"); t.textContent = btn.title; t.classList.add("show"); clearTimeout(timer); timer = setTimeout(() => t.classList.remove("show"), 2600);
  };
  sys.addEventListener?.("change", apply);
  apply();
  const style = () => `https://tiles.openfreemap.org/styles/${dark() ? "fiord" : "liberty"}`;
  // The map in the page's theme: a new style drops the page's own layers, its "style.load" adds them again.
  function follow(map) { let was = style(); heard.push(() => { if (style() !== was) map.setStyle(was = style(), {diff: false}); }); }
  // MapLibre's own hints, in Polish: a map with cooperativeGestures shows them
  const words = {"CooperativeGesturesHandler.MobileHelpText": "Przesuń mapę dwoma palcami", "CooperativeGesturesHandler.WindowsHelpText": "Przytrzymaj Ctrl i przewiń, aby przybliżyć mapę",
    "CooperativeGesturesHandler.MacHelpText": "Przytrzymaj ⌘ i przewiń, aby przybliżyć mapę"};
  return {dark, style, follow, words, changed: f => heard.push(f)};
})();
