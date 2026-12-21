/* Menu hamburger : panneau latéral (<dialog>), fermeture par Échap, clic sur le fond ou le bouton. */
(function () {
  var menu = document.getElementById("menu");
  var opener = document.querySelector("[data-menu-open]");
  if (!menu || !opener) return;

  function open() {
    if (typeof menu.showModal === "function") menu.showModal();
    else menu.setAttribute("open", "");
    opener.setAttribute("aria-expanded", "true");
    document.documentElement.classList.add("menu-open");
  }
  function close() {
    if (typeof menu.close === "function" && menu.open) menu.close();
    else menu.removeAttribute("open");
  }
  menu.addEventListener("close", function () {
    opener.setAttribute("aria-expanded", "false");
    document.documentElement.classList.remove("menu-open");
    opener.focus();
  });
  opener.setAttribute("aria-expanded", "false");
  opener.addEventListener("click", open);
  menu.querySelectorAll("[data-menu-close]").forEach(function (b) { b.addEventListener("click", close); });
  // Clic sur le fond assombri (en dehors du panneau)
  menu.addEventListener("click", function (e) {
    var r = menu.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) close();
  });
})();
