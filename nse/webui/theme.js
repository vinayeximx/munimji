// Runs in <head>, before the page paints: applies the saved theme so the page never flashes
// the wrong colours, then loads the web fonts without making the page wait for Google.
(function () {
  try {
    var d = document.documentElement, t = localStorage.getItem("theme") || "raat";
    if (t === "auto") t = matchMedia("(prefers-color-scheme: light)").matches ? "din" : "raat";
    if (["raat", "din", "bahi", "led"].indexOf(t) >= 0) d.dataset.theme = t;
    if (localStorage.getItem("view") === "compact") d.dataset.view = "compact";
    if (localStorage.getItem("size") === "big") d.dataset.size = "big";
  } catch (e) { /* private mode: defaults */ }
  // added by script, so the stylesheet does not block the first paint; until it arrives the
  // page uses the fallback fonts named in style.css
  var f = document.createElement("link");
  f.rel = "stylesheet";
  f.href = "https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@500;600;700&family=Hind:wght@400;500;600" +
    "&family=JetBrains+Mono:wght@500&family=Kalam:wght@400;700&family=Courier+Prime:wght@400;700" +
    "&family=DotGothic16&family=Share+Tech+Mono&display=swap";
  document.head.appendChild(f);
})();
