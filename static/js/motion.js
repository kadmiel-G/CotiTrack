/* Animations après une action. Elles ne portent jamais l'information seules : le
   message écrit reste en haut de la page, et rien ne bouge si la personne a choisi
   « Sans » dans Paramètres ou dans son téléphone. */
(function () {
    /* Le serveur marque le message (extra_tags) : c'est lui qui sait si l'action a réussi. */
    var MOMENTS = {
        "fx-sent": { text: "En attente", icon: "coin", time: 1700 },
        "fx-done": { text: "Confirmé", icon: "check", burst: true, time: 1500 },
        "fx-create": { text: "Créée", icon: "check", burst: true, time: 1500 },
        "fx-join": { text: "Bienvenue", icon: "check", confetti: true, time: 2300 },
        "fx-launch": { text: "C'est parti", icon: "check", confetti: true, time: 2300 },
        "fx-receive": { text: "Bien reçu", icon: "coin", confetti: true, time: 2300 }
    };
    var COLORS = ["#f5b82e", "#0057e6", "#ff9a7b", "#0b7a3a", "#a3124a"];

    function bits(box, name, count, place) {
        for (var i = 0; i < count; i += 1) {
            var bit = document.createElement("i");
            bit.className = "hex " + name;
            bit.style.background = COLORS[i % COLORS.length];
            place(bit.style, i);
            box.appendChild(bit);
        }
    }
    function play(kind) {
        var moment = MOMENTS[kind];
        var box = document.createElement("div");
        box.className = "moment " + kind;
        box.setAttribute("aria-hidden", "true");
        box.innerHTML = '<div class="hex moment-seal">' + (moment.icon === "check"
            ? '<svg viewBox="0 0 48 48"><path d="m11 25 9 9 17-19" pathLength="1"/></svg>'
            : '<span class="moment-slot"><i class="hex moment-coin"></i></span>') + "<b></b></div>";
        box.querySelector("b").textContent = moment.text;
        if (moment.burst) {
            bits(box, "moment-spark", 10, function (style, i) {
                var angle = i / 10 * 2 * Math.PI;
                style.setProperty("--x", Math.round(Math.cos(angle) * 142) + "px");
                style.setProperty("--y", Math.round(Math.sin(angle) * 142) + "px");
            });
        }
        if (moment.confetti) {
            bits(box, "moment-fall", 26, function (style, i) {
                /* Le nombre d'or répartit les morceaux sans hasard ni paquets. */
                style.left = (i * 61.8 % 100) + "%";
                style.setProperty("--size", 9 + i * 7 % 9 + "px");
                style.setProperty("--turn", (i % 2 ? -1 : 1) * (180 + i * 37 % 200) + "deg");
                style.animationDelay = (i * 53 % 500) + "ms";
            });
        }
        document.body.appendChild(box);
        setTimeout(function () { box.remove(); }, moment.time);
    }
    var kinds = Object.keys(MOMENTS).filter(function (kind) { return document.querySelector(".messages ." + kind); });
    if (kinds.length && ctMoves()) { play(kinds[0]); }

    /* La cloche sonne une fois, quand il y a du nouveau. */
    var badge = document.querySelector(".bell b");
    try {
        var unread = badge ? badge.textContent : "";
        if (unread && unread !== sessionStorage.getItem("ct-unread")) { badge.parentNode.classList.add("is-ringing"); }
        sessionStorage.setItem("ct-unread", unread);
    } catch (e) { /* stockage bloqué */ }

    /* Réseau lent : le bouton montre que l'envoi est en cours, et un second appui
       n'envoie pas deux fois. */
    var sending = null;
    function release() {
        if (!sending) { return; }
        clearTimeout(sending.wait);
        clearTimeout(sending.limit);
        if (sending.button) { sending.button.classList.remove("is-sending"); }
        sending = null;
    }
    document.addEventListener("submit", function (event) {
        if (event.defaultPrevented) { return; }
        if (sending && sending.form === event.target) { event.preventDefault(); return; }
        release();
        var button = event.submitter || event.target.querySelector("button:not([type=button])");
        sending = {
            form: event.target,
            button: button,
            wait: setTimeout(function () { if (button) { button.classList.add("is-sending"); } }, 250),
            limit: setTimeout(release, 10000)
        };
    });
    window.addEventListener("pageshow", release);
})();
