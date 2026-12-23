/* Éditeur de visage : aperçu en direct. Sans JavaScript, le formulaire marche
   aussi, l'aperçu se met alors à jour à l'enregistrement. */
(function () {
    var editor = document.querySelector("[data-visage]");
    if (!editor) { return; }
    var data = JSON.parse(document.getElementById("visage-data").textContent);
    var sprite = editor.dataset.visage;
    var preview = editor.querySelector("[data-preview]");
    var NS = "http://www.w3.org/2000/svg";

    function parts() {
        var chosen = {};
        data.fields.forEach(function (name) {
            chosen[name] = editor.querySelector('input[name="' + name + '"]:checked').value;
        });
        return chosen;
    }

    /* Même règle que faces.layers() côté serveur. */
    function draw(box, chosen) {
        var svg = document.createElementNS(NS, "svg");
        svg.setAttribute("viewBox", "0 0 100 116");
        svg.setAttribute("aria-hidden", "true");
        data.layers.forEach(function (layer) {
            var conditions = layer[2];
            var kept = Object.keys(conditions).every(function (name) {
                return conditions[name].indexOf(chosen[name]) !== -1;
            });
            if (!kept) { return; }
            var use = document.createElementNS(NS, "use");
            use.setAttribute("href", sprite + "#" + layer[0]);
            use.setAttribute("color", layer[1] ? chosen[layer[1]] : "currentColor");
            svg.appendChild(use);
        });
        box.replaceChildren(svg);
    }

    function show(name, visible) {
        editor.querySelector('[data-field="' + name + '"]').hidden = !visible;
    }

    function refresh() {
        var chosen = parts();
        var fabric = data.fabric.indexOf(chosen.coiffe) !== -1;
        draw(preview, chosen);
        editor.querySelectorAll("[data-option]").forEach(function (label) {
            var option = Object.assign({}, chosen);
            option[label.dataset.option] = label.querySelector("input").value;
            draw(label.querySelector(".face"), option);
        });
        show("tissu", fabric);
        show("cheveux", (!fabric && chosen.coiffe !== "chauve") || chosen.barbe !== "sans");
    }

    function choose(chosen) {
        Object.keys(chosen).forEach(function (name) {
            editor.querySelector('input[name="' + name + '"][value="' + chosen[name] + '"]').checked = true;
        });
        refresh();
    }

    editor.addEventListener("change", refresh);
    editor.querySelectorAll("[data-preset]").forEach(function (link) {
        link.addEventListener("click", function (event) {
            event.preventDefault();
            choose(data.presets[link.dataset.preset]);
        });
    });

    var shuffle = editor.querySelector("[data-shuffle]");
    shuffle.hidden = false;
    shuffle.addEventListener("click", function () {
        var chosen = {};
        data.fields.forEach(function (name) {
            var inputs = editor.querySelectorAll('input[name="' + name + '"]');
            chosen[name] = inputs[Math.floor(Math.random() * inputs.length)].value;
        });
        choose(chosen);
    });

    /* Une rubrique à la fois. */
    var tabs = editor.querySelector("[data-tabs]");
    var buttons = tabs.querySelectorAll("button");
    function open(name) {
        buttons.forEach(function (button) {
            button.setAttribute("aria-pressed", button.dataset.tab === name);
        });
        editor.querySelectorAll("[data-group]").forEach(function (group) {
            group.hidden = group.dataset.group !== name;
        });
    }
    tabs.hidden = false;
    buttons.forEach(function (button) {
        button.addEventListener("click", function () { open(button.dataset.tab); });
    });
    open(buttons[0].dataset.tab);
    refresh();
})();
