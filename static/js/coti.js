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
    var root = document.documentElement;
    box.querySelectorAll("input").forEach(function (input) {
        input.checked = input.value === (root.dataset[input.name] || "");
    });
    box.addEventListener("change", function (event) {
        var input = event.target;
        if (input.value) { root.dataset[input.name] = input.value; } else { delete root.dataset[input.name]; }
        try {
            localStorage.setItem("ct-prefs", JSON.stringify({ size: root.dataset.size, motion: root.dataset.motion }));
        } catch (e) {}
    });
});
