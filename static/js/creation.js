/* Création d'une tontine en trois étapes. Le formulaire reste unique : seule la
   dernière étape l'envoie, et le serveur vérifie tout. */
(function () {
    var form = document.querySelector("[data-wizard]");
    if (!form) { return; }
    var steps = Array.prototype.slice.call(form.querySelectorAll("[data-step]"));
    var back = form.querySelector("[data-wizard-back]");
    var next = form.querySelector("[data-wizard-next]");
    var progress = form.querySelector(".wizard-progress");
    var amount = form.elements.contribution_amount;
    var currency = form.elements.currency;
    var interval = form.querySelector("[data-interval]");
    var crew = 8, current = 0;
    var LABELS = { XOF: "FCFA", XAF: "FCFA" };
    var UNITS = { QUOTIDIENNE: ["jour", "jours"], HEBDOMADAIRE: ["semaine", "semaines"], MENSUELLE: ["mois", "mois"] };

    function find(selector) { return form.querySelector(selector); }
    function money(value) {
        return value.toLocaleString("fr-FR", { maximumFractionDigits: 2 }) + "\u00a0" + (LABELS[currency.value] || currency.value);
    }
    /* « 10 000 » pendant la saisie, « 10000 » à l'envoi. */
    function typed() { return parseFloat(amount.value.replace(/[\s\u00a0\u202f]/g, "").replace(",", ".")) || 0; }
    function group() {
        var digits = amount.value.replace(/[\s\u00a0\u202f]/g, "");
        if (/^\d+$/.test(digits)) { amount.value = Number(digits).toLocaleString("fr-FR"); }
    }
    function frequency() { return form.elements.frequency.value; }

    function refresh() {
        var value = typed();
        amount.setCustomValidity(amount.value && value <= 0 ? "Écris un montant plus grand que zéro." : "");
        var custom = frequency() === "PERSONNALISEE";
        find("[data-currency]").textContent = LABELS[currency.value] || currency.value;
        find("[data-amounts]").hidden = !LABELS[currency.value];
        form.querySelectorAll("[data-amount]").forEach(function (chip) {
            chip.setAttribute("aria-pressed", String(parseFloat(chip.dataset.amount) === value));
        });
        interval.hidden = !custom;
        form.elements.interval_days.required = custom;
        find("[data-crew-count]").textContent = crew;
        find("[data-crew-less]").disabled = crew <= 2;
        find("[data-payout]").hidden = !value;
        if (value * crew !== shown || !value) { count(value * crew); } else { find("[data-payout-amount]").textContent = money(shown); }

        var name = form.elements.name.value.trim();
        find("[data-recap]").hidden = !value || !name;
        find("[data-recap-name]").textContent = name;
        var unit = UNITS[frequency()];
        var days = parseInt(form.elements.interval_days.value, 10) || 0;
        var rhythm = unit ? "par " + unit[0] : "tous les " + days + " jours";
        var length = unit ? crew + " " + unit[1] : crew * days + " jours";
        find("[data-recap-text]").textContent = "Chaque membre verse " + money(value) + " " + rhythm + ". À " + crew +
            ", chacun reçoit " + money(value * crew) + " à son tour, et la tontine dure " + length + ".";
    }

    /* La somme reçue compte jusqu'à sa nouvelle valeur. */
    var shown = 0, counting = 0;
    function count(target) {
        var from = shown, start = 0;
        cancelAnimationFrame(counting);
        if (!ctMoves() || !from) { shown = target; find("[data-payout-amount]").textContent = money(target); return; }
        counting = requestAnimationFrame(function step(now) {
            start = start || now;
            var part = Math.min((now - start) / 350, 1);
            shown = part < 1 ? Math.round(from + (target - from) * (1 - Math.pow(1 - part, 3))) : target;
            find("[data-payout-amount]").textContent = money(shown);
            /* Les lecteurs d'écran n'annoncent que la somme finale. */
            find("[data-payout]").setAttribute("aria-busy", String(part < 1));
            if (part < 1) { counting = requestAnimationFrame(step); }
        });
    }

    function show(index, focus) {
        var forward = index > current;
        current = index;
        steps.forEach(function (step, i) { step.hidden = i !== index; });
        find("[data-wizard-count]").textContent = "Étape " + (index + 1) + " sur " + steps.length;
        progress.querySelectorAll("i").forEach(function (bar, i) { bar.classList.toggle("is-on", i <= index); });
        back.textContent = index ? "Retour" : "Annuler";
        next.textContent = index === steps.length - 1 ? "Créer la tontine" : "Continuer";
        refresh();
        if (focus) {
            window.scrollTo(0, 0);
            ctSlide(steps[index], forward);
            steps[index].querySelector("h1").focus({ preventScroll: true });
        }
    }

    function invalid(step) {
        return Array.prototype.find.call(step.querySelectorAll("input, select, textarea"), function (field) {
            return !field.closest("[hidden]") && !field.checkValidity();
        });
    }

    form.addEventListener("submit", function (event) {
        var wrong = invalid(steps[current]);
        if (wrong) {
            event.preventDefault();
            wrong.reportValidity();
        } else if (current < steps.length - 1) {
            event.preventDefault();
            history.pushState({ step: current + 1 }, "");
            show(current + 1, true);
        } else {
            amount.value = typed();
        }
    });
    back.addEventListener("click", function (event) {
        if (!current) { return; }
        event.preventDefault();
        if (history.state && history.state.step === current && !history.state.first) { history.back(); } else { show(current - 1, true); }
    });
    /* Le bouton retour du téléphone revient à l'étape d'avant, sans rien effacer. */
    window.addEventListener("popstate", function (event) {
        show(event.state && event.state.step ? event.state.step : 0, true);
    });
    form.addEventListener("click", function (event) {
        var chip = event.target.closest("[data-amount]");
        if (chip) { amount.value = chip.dataset.amount; group(); }
        if (event.target.closest("[data-crew-more]")) { crew += 1; }
        if (event.target.closest("[data-crew-less]")) { crew = Math.max(2, crew - 1); }
        refresh();
    });
    amount.addEventListener("input", function () {
        /* On ne regroupe que si le curseur est à la fin, pour ne pas le déplacer. */
        if (amount.selectionStart === amount.value.length) { group(); }
    });
    amount.addEventListener("blur", group);
    form.addEventListener("input", refresh);
    form.addEventListener("change", refresh);

    amount.type = "text";
    amount.value = amount.value.replace(/[.,]0+$/, "");
    group();
    /* Retour sur la page après l'envoi : le montant est de nouveau groupé. */
    window.addEventListener("pageshow", group);
    progress.hidden = false;
    find("[data-crew]").hidden = false;
    /* Après un refus du serveur, on rouvre l'étape à corriger. */
    var start = steps.findIndex(function (step) { return step.querySelector(".errorlist"); });
    start = Math.max(start, 0);
    history.replaceState({ step: start, first: true }, "");
    show(start, false);
})();
