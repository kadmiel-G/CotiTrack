/* Paramètres → Apparence : enregistre les choix (localStorage) et les applique en direct.
   La lecture au chargement de chaque page est faite dans _head.html. */
(function () {
  var box = document.querySelector("[data-prefs]");
  if (!box) return;
  var KEY = "ct-prefs";
  var KEYS = ["theme", "accent", "size", "font", "radius", "shadow", "density", "motion"];
  var FONTS = { rounded: "Nunito:wght@400;600;800", readable: "Atkinson+Hyperlegible:wght@400;700" };
  var media = matchMedia("(prefers-color-scheme: dark)");
  var d = document.documentElement;

  function load() { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { return {}; } }
  function save(p) { try { localStorage.setItem(KEY, JSON.stringify(p)); } catch (e) {} }

  function apply(p) {
    var theme = p.theme || "system";
    d.dataset.theme = theme === "dark" || (theme === "system" && media.matches) ? "dark" : "light";
    KEYS.slice(1).forEach(function (k) { if (p[k]) d.dataset[k] = p[k]; else delete d.dataset[k]; });
    if (FONTS[p.font] && !document.getElementById("font-" + p.font)) {
      var link = document.createElement("link");
      link.id = "font-" + p.font;
      link.rel = "stylesheet";
      link.href = "https://fonts.googleapis.com/css2?family=" + FONTS[p.font] + "&display=swap";
      document.head.appendChild(link);
    }
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = d.dataset.theme === "dark" ? "#0b1220" : "#021342";
  }

  function sync(p) {
    KEYS.forEach(function (k) {
      var value = p[k] || (k === "theme" ? "system" : "");
      box.querySelectorAll('input[name="' + k + '"]').forEach(function (i) { i.checked = i.value === value; });
    });
  }

  var prefs = load();
  sync(prefs);
  box.addEventListener("change", function (e) {
    if (!e.target.name || KEYS.indexOf(e.target.name) < 0) return;
    prefs[e.target.name] = e.target.value;
    if (!prefs[e.target.name] || (e.target.name === "theme" && e.target.value === "system")) delete prefs[e.target.name];
    save(prefs);
    apply(prefs);
  });
  box.querySelector("[data-prefs-reset]").addEventListener("click", function () {
    prefs = {};
    save(prefs);
    apply(prefs);
    sync(prefs);
  });
  media.addEventListener("change", function () { apply(prefs); });
})();
