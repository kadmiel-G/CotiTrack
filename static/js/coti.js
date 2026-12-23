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
