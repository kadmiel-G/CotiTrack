/* Dessine l'image « C'est mon tour ! » sur le téléphone, puis la partage.
   Rien n'est envoyé au serveur. */
(function () {
    var box = document.querySelector("[data-share]");
    if (!box) { return; }
    var canvas = box.querySelector("canvas");
    var ctx = canvas.getContext("2d");
    var showAmount = box.querySelector("[data-show-amount]");
    var shareButton = box.querySelector("[data-share-image]");
    var saveButton = box.querySelector("[data-save-image]");
    var textLink = box.querySelector("[data-share-text]");
    var DISPLAY = '"Bricolage Grotesque", "Figtree", system-ui, sans-serif';
    var INK = "#021342";
    var portrait = null, logo = null, file = null, drawing = 0;

    function line() {
        return showAmount.checked ? "J'ai reçu " + box.dataset.amount : "Ma cagnotte est arrivée";
    }

    function hexagon(x, y, w) {
        var h = w * 1.155;
        ctx.beginPath();
        [[0, -0.5], [0.5, -0.25], [0.5, 0.25], [0, 0.5], [-0.5, 0.25], [-0.5, -0.25]].forEach(function (p) {
            ctx.lineTo(x + p[0] * w, y + p[1] * h);
        });
        ctx.closePath();
    }

    /* Réduit la taille si le texte dépasse, par exemple avec un gros montant. */
    function text(value, y, size, weight) {
        do {
            ctx.font = weight + " " + size + "px " + DISPLAY;
            size -= 4;
        } while (ctx.measureText(value).width > 940 && size > 30);
        ctx.fillText(value, 540, y);
    }

    function draw() {
        ctx.fillStyle = "#f5b82e";
        ctx.fillRect(0, 0, 1080, 1350);
        [[110, 190, 64, "#ff7a59"], [960, 150, 88, "#0057e6"], [170, 470, 44, "#a3124a"],
         [930, 430, 52, "#ffffff"], [90, 730, 78, "#0057e6"], [985, 720, 62, "#a3124a"],
         [280, 90, 34, "#ffffff"], [800, 80, 30, "#a3124a"]].forEach(function (c) {
            hexagon(c[0], c[1], c[2]);
            ctx.fillStyle = c[3];
            ctx.fill();
        });
        hexagon(540, 450, 610);
        ctx.fillStyle = "#ffffff";
        ctx.fill();
        ctx.save();
        hexagon(540, 450, 554);
        ctx.clip();
        ctx.textAlign = "center";
        if (portrait) {
            ctx.drawImage(portrait, 263, 450 - 321, 554, 642.6);
        } else {
            ctx.fillStyle = "#ffe3d8";
            ctx.fillRect(263, 129, 554, 642);
            ctx.fillStyle = INK;
            ctx.textBaseline = "middle";
            ctx.font = "800 220px " + DISPLAY;
            ctx.fillText(box.dataset.initials, 540, 465);
            ctx.textBaseline = "alphabetic";
        }
        ctx.restore();
        ctx.textAlign = "center";
        ctx.fillStyle = INK;
        text("C'est mon tour !", 950, 130, 800);
        text(line(), 1040, 66, 700);
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        if (ctx.roundRect) { ctx.roundRect(340, 1140, 400, 120, 36); } else { ctx.rect(340, 1140, 400, 120); }
        ctx.fill();
        if (logo) { ctx.drawImage(logo, 378, 1164, 61, 72); }
        ctx.textAlign = "left";
        ctx.fillStyle = INK;
        ctx.font = "800 54px " + DISPLAY;
        ctx.fillText("CotiTrack", 454, 1219);
    }

    function refresh() {
        var current = ++drawing;
        draw();
        file = null;
        canvas.setAttribute("aria-label", "Image à partager : C'est mon tour ! " + line() + ".");
        textLink.href = "https://wa.me/?text=" + encodeURIComponent(
            "C'est mon tour ! " + line() + ". On cotise ensemble avec CotiTrack : " + box.dataset.url
        );
        canvas.toBlob(function (blob) {
            /* Un dessin plus récent a pu commencer : on ne garde que le dernier. */
            if (!blob || current !== drawing) { return; }
            file = new File([blob], "c-est-mon-tour.png", { type: "image/png" });
            shareButton.hidden = !(navigator.canShare && navigator.canShare({ files: [file] }));
        }, "image/png");
    }

    function load(src) {
        return new Promise(function (resolve) {
            var image = new Image();
            image.onload = function () { resolve(image); };
            image.onerror = function () { resolve(null); };
            image.src = src;
        });
    }

    /* Un modèle est une seule pièce ; un visage composé en a plusieurs, chacune avec sa couleur. */
    function loadPortrait() {
        var layers = JSON.parse(document.getElementById("face-layers").textContent);
        var source = layers.length ? box.dataset.pieces : box.dataset.portraits;
        if (!layers.length && box.dataset.portrait) { layers = [[box.dataset.portrait, ""]]; }
        if (!layers.length) { return Promise.resolve(null); }
        return fetch(source).then(function (r) { return r.text(); }).then(function (text) {
            var sprite = new DOMParser().parseFromString(text, "image/svg+xml");
            var drawn = layers.map(function (layer) {
                var symbol = sprite.getElementById(layer[0]);
                if (!symbol) { return ""; }
                return '<g color="' + (layer[1] || "#000") + '">' + Array.from(symbol.childNodes).map(function (n) {
                    return new XMLSerializer().serializeToString(n);
                }).join("") + "</g>";
            }).join("");
            if (!drawn) { return null; }
            var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="1160" viewBox="0 0 100 116">' + drawn + "</svg>";
            return load("data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg));
        }).catch(function () { return null; });
    }

    showAmount.addEventListener("change", refresh);
    shareButton.addEventListener("click", function () {
        if (!file) { return; }
        navigator.share({ files: [file], text: "C'est mon tour ! On cotise ensemble avec CotiTrack : " + box.dataset.url })
            .catch(function () { /* Partage fermé par la personne. */ });
    });
    saveButton.addEventListener("click", function () {
        if (!file) { return; }
        var link = document.createElement("a");
        link.href = URL.createObjectURL(file);
        link.download = file.name;
        link.click();
        setTimeout(function () { URL.revokeObjectURL(link.href); }, 1000);
    });

    refresh();
    Promise.all([
        loadPortrait(), load(box.dataset.logo),
        document.fonts ? document.fonts.load('800 60px "Bricolage Grotesque"').catch(function () {}) : null
    ]).then(function (loaded) {
        portrait = loaded[0];
        logo = loaded[1];
        refresh();
    });
})();
