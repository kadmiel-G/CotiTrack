/* Animation d'ouverture CotiTrack.
   _head.html pose la classe .ct-splash sur <html> à la première page d'une
   session ; ce script lance alors l'animation (voir static/css/splash.css),
   envoie le logo se poser sur celui de l'en-tête, puis retire l'écran.
   Toucher l'écran le fait disparaître tout de suite. */
(function () {
  var root = document.documentElement;
  if (!root.classList.contains("ct-splash")) return;

  var screen = document.getElementById("ct-splash");
  var done = false;
  function end() {
    if (done) return;
    done = true;
    root.classList.remove("ct-splash");
    if (screen) screen.remove();
  }
  if (!screen) { end(); return; }

  var fly = screen.querySelector(".ct-fly");

  // Logo de l'en-tête réellement visible sur cette page (il y en a deux sur
  // les pages de connexion : un pour mobile, un pour ordinateur).
  var target = null;
  var marks = document.querySelectorAll(".brand-mark");
  for (var i = 0; i < marks.length; i++) {
    var r = marks[i].getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < window.innerHeight) { target = r; break; }
  }

  if (target) {
    var f = fly.getBoundingClientRect();
    fly.style.setProperty("--fx", (target.left + target.width / 2 - (f.left + f.width / 2)) + "px");
    fly.style.setProperty("--fy", (target.top + target.height / 2 - (f.top + f.height / 2)) + "px");
    fly.style.setProperty("--fs", String(target.height / f.height));
  }

  screen.classList.add("go");
  screen.addEventListener("click", end);
  setTimeout(end, 2050);
})();
