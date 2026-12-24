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

/* Le contenu arrive du côté où l'on va : à droite pour avancer, à gauche pour revenir. */
function ctSlide(element, forward) {
    element.classList.remove("slide-next", "slide-prev");
    void element.offsetWidth;
    element.classList.add(forward ? "slide-next" : "slide-prev");
}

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

/* Onglets d'une tontine : sans JavaScript, tout reste affiché à la suite. */
(function () {
    var nav = document.querySelector("[data-tabs]");
    if (!nav) { return; }
    var tabs = Array.prototype.slice.call(nav.querySelectorAll("a"));
    var panels = tabs.map(function (tab) { return document.querySelector(tab.getAttribute("href")); });
    var KEY = "ct-tab:" + location.pathname;

    function show(index) {
        tabs.forEach(function (tab, i) {
            if (i === index) { tab.setAttribute("aria-current", "true"); } else { tab.removeAttribute("aria-current"); }
            panels[i].hidden = i !== index;
        });
    }
    /* L'onglet qui contient la cible d'un lien, par exemple #projet dans Infos. */
    function indexOf(hash) {
        var target = hash.length > 1 && document.getElementById(hash.slice(1));
        return target ? panels.findIndex(function (panel) { return panel.contains(target); }) : -1;
    }
    function follow() {
        var index = indexOf(location.hash);
        if (index < 0) { return; }
        show(index);
        if (panels[index].id !== location.hash.slice(1)) { document.getElementById(location.hash.slice(1)).scrollIntoView(); }
    }
    nav.addEventListener("click", function (event) {
        var index = tabs.indexOf(event.target.closest("a"));
        if (index < 0) { return; }
        event.preventDefault();
        var before = panels.findIndex(function (panel) { return !panel.hidden; });
        history.replaceState(null, "", tabs[index].getAttribute("href"));
        show(index);
        if (index !== before) { ctSlide(panels[index], index > before); }
    });
    window.addEventListener("hashchange", follow);
    /* Après un formulaire, on revient dans le même onglet. */
    var back = "";
    try { back = sessionStorage.getItem(KEY) || ""; sessionStorage.removeItem(KEY); } catch (e) { /* stockage bloqué */ }
    document.addEventListener("submit", function (event) {
        var index = panels.findIndex(function (panel) { return panel.contains(event.target); });
        try { if (index >= 0) { sessionStorage.setItem(KEY, "#" + panels[index].id); } } catch (e) { /* idem */ }
    });
    show(Math.max(indexOf(back), 0));
    follow();
    document.documentElement.classList.add("tabs-ready");
})();
