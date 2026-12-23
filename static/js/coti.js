/* Petits comportements communs : copier un texte, afficher un mot de passe. */
document.addEventListener("click", function (event) {
    var copy = event.target.closest("[data-copy]");
    if (copy) {
        var done = function () {
            var label = copy.textContent;
            copy.textContent = "Copié";
            setTimeout(function () { copy.textContent = label; }, 2000);
        };
        var fallback = function () {
            var area = document.createElement("textarea");
            area.value = copy.dataset.copy;
            document.body.appendChild(area);
            area.select();
            if (document.execCommand("copy")) { done(); }
            area.remove();
        };
        if (navigator.clipboard) {
            navigator.clipboard.writeText(copy.dataset.copy).then(done, fallback);
        } else {
            fallback();
        }
    }
});
document.addEventListener("change", function (event) {
    if (event.target.matches("[data-show-passwords]")) {
        event.target.form.querySelectorAll("[name^=password]").forEach(function (input) {
            input.type = event.target.checked ? "text" : "password";
        });
    }
});

/* Menu : panneau latéral. Échap, le bouton ou un appui à côté le ferment. */
document.addEventListener("click", function (event) {
    var menu = document.getElementById("menu");
    if (!menu) { return; }
    if (event.target.closest("[data-menu-open]")) {
        if (menu.showModal) { menu.showModal(); } else { menu.setAttribute("open", ""); }
    } else if (event.target.closest("[data-menu-close]") || event.target === menu) {
        if (menu.close) { menu.close(); } else { menu.removeAttribute("open"); }
    }
});

/* Paramètres, Affichage : appliqué tout de suite et gardé sur cet appareil. */
document.addEventListener("DOMContentLoaded", function () {
    var box = document.querySelector("[data-prefs]");
    if (!box) { return; }
    /* ctPrefs et ctApply viennent de templates/_head.html. */
    box.querySelectorAll("input").forEach(function (input) {
        input.checked = input.value === (ctPrefs[input.name] || "");
    });
    box.addEventListener("change", function (event) {
        ctPrefs[event.target.name] = event.target.value;
        ctApply();
        try { localStorage.setItem("ct-prefs", JSON.stringify(ctPrefs)); } catch (e) {}
    });
});

/* La ruche : on peut arrêter l'animation (choix gardé sur l'appareil), et elle
   s'arrête seule hors de l'écran pour ménager la batterie. */
(function () {
    var hives = document.querySelectorAll("[data-hive]");
    if (!hives.length || matchMedia("(prefers-reduced-motion: reduce)").matches) { return; }
    var stopped = false;
    try { stopped = localStorage.getItem("ct-hive") === "stop"; } catch (e) { /* stockage bloqué */ }
    hives.forEach(function (hive) {
        var button = hive.closest(".hive-box").querySelector("[data-hive-pause]");
        var visible = true;
        function apply() {
            hive.classList.toggle("is-paused", stopped || !visible);
            button.textContent = stopped ? "Relancer l'animation" : "Arrêter l'animation";
        }
        button.hidden = false;
        button.addEventListener("click", function () {
            stopped = !stopped;
            try { localStorage.setItem("ct-hive", stopped ? "stop" : "play"); } catch (e) { /* idem */ }
            apply();
        });
        if ("IntersectionObserver" in window) {
            new IntersectionObserver(function (entries) {
                visible = entries[entries.length - 1].isIntersecting;
                apply();
            }).observe(hive);
        }
        apply();
    });
})();
