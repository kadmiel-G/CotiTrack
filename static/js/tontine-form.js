/* Création de tontine : montants rapides, intervalle affiché seulement si « Personnalisée »,
   aperçu en direct (cagnotte par tour, durée du cycle). */
(function () {
  var form = document.querySelector("[data-tontine-form]");
  if (!form) return;
  var $ = function (s) { return document.querySelector(s); };
  var name = form.querySelector('[name="name"]');
  var amount = form.querySelector('[name="contribution_amount"]');
  var currency = form.querySelector('[name="currency"]');
  var freq = form.querySelector('[name="frequency"]');
  var interval = form.querySelector('[name="interval_days"]');
  var intervalBox = form.querySelector("[data-interval]");
  var members = $("[data-sum-members]");
  var FREQ = { QUOTIDIENNE: ["par jour", 1, "jour"], HEBDOMADAIRE: ["par semaine", 7, "semaine"], MENSUELLE: ["par mois", 30, "mois"] };

  function fmt(n) { return Math.round(n).toLocaleString("fr-FR").replace(/[\u202f\u00a0]/g, "\u202f"); }
  function cur() { var c = (currency && currency.value || "XOF").toUpperCase(); return c === "XOF" || c === "XAF" ? "FCFA" : c; }

  function duration(n) {
    var f = freq && freq.value;
    if (FREQ[f]) {
      if (f === "MENSUELLE") return n + " mois";
      if (f === "HEBDOMADAIRE") return n + " semaine" + (n > 1 ? "s" : "");
      return n + " jour" + (n > 1 ? "s" : "");
    }
    var d = parseInt(interval && interval.value, 10);
    return d > 0 ? (n * d) + " jours" : "—";
  }

  function update() {
    var n = parseInt(members.value, 10);
    var a = parseFloat(amount && amount.value);
    $("[data-sum-name]").textContent = (name && name.value.trim()) || "Ma tontine";
    $("[data-sum-members-label]").textContent = n;
    $("[data-sum-amount]").textContent = a > 0 ? fmt(a) + " " + cur() : "—";
    var f = freq && freq.value;
    $("[data-sum-freq]").textContent = FREQ[f] ? FREQ[f][0] : (interval && interval.value ? "tous les " + interval.value + " jours" : "");
    $("[data-sum-pot]").textContent = a > 0 ? fmt(a * (n - 1)) + " " + cur() : "—";
    $("[data-sum-duration]").textContent = duration(n);
    if (intervalBox) intervalBox.hidden = f !== "PERSONNALISEE";
    form.querySelectorAll("[data-amount]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.amount === String(amount.value))); });
  }

  form.querySelectorAll("[data-amount]").forEach(function (b) {
    b.addEventListener("click", function () { amount.value = b.dataset.amount; update(); amount.focus(); });
  });
  form.addEventListener("input", update);
  form.addEventListener("change", update);
  members.addEventListener("input", update);
  update();
})();
