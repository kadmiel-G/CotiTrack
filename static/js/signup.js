/* Inscription : les règles du mot de passe se cochent pendant la saisie. Le serveur
   vérifie tout de nouveau (accounts/forms.py et validators.py) ; ici on évite un aller-retour. */
(function () {
    var form = document.querySelector("[data-signup]");
    if (!form || !String.prototype.normalize) { return; }
    var password = form.elements.password1;
    var list = form.querySelector("[data-password-rules]");
    var help = form.querySelector("[data-password-help]");

    /* Même calcul que Django : part des caractères en commun, à partir de 70 %. */
    function tooClose(text, value) {
        var size = Array.from(text).length, length = Array.from(value).length;
        if (!length || (size >= 10 * length && length < 0.35 * size)) { return false; }
        var left = {}, common = 0;
        Array.from(value).forEach(function (c) { left[c] = (left[c] || 0) + 1; });
        Array.from(text).forEach(function (c) { if (left[c] > 0) { left[c] -= 1; common += 1; } });
        return 2 * common / (size + length) >= 0.7;
    }
    function likeMe(text) {
        var name = form.elements.username.value.trim().toLowerCase();
        return [name, name.replace(/[^\p{L}\p{N}_.@+-]+/gu, "_"), form.elements.email.value.trim().toLowerCase()].some(function (value) {
            return value.split(/[^\p{L}\p{N}_]+/u).concat(value).some(function (part) { return tooClose(text.toLowerCase(), part); });
        });
    }
    function check() {
        var text = password.value;
        var rules = { length: Array.from(text).length >= 8, letters: /\D/.test(text), name: text !== "" && !likeMe(text) };
        var good = true;
        list.querySelectorAll("[data-rule]").forEach(function (item) {
            var ok = rules[item.dataset.rule];
            item.classList.toggle("is-ok", ok);
            good = good && ok;
        });
        list.hidden = !text;
        help.hidden = !!text;
        return good;
    }
    ["username", "email", "password1"].forEach(function (name) { form.elements[name].addEventListener("input", check); });
    form.addEventListener("submit", function (event) {
        var phone = /(?:\d[\s.-]?){8}/.test(form.elements.username.value);
        form.querySelector("[data-name-phone]").hidden = !phone;
        if (phone) { event.preventDefault(); form.elements.username.focus(); return; }
        if (!password.value || check()) { list.classList.remove("is-refused"); return; }
        event.preventDefault();
        list.classList.add("is-refused");
        password.focus();
    });
})();
