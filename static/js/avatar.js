/* Photo de profil : recadrage carré au centre, 256 px, JPEG ~85 %, dans le navigateur.
   Le serveur ne reçoit qu'une petite image (quelques dizaines de Ko). */
(function () {
  var form = document.querySelector("[data-avatar-form]");
  if (!form) return;
  var file = form.querySelector("[data-avatar-file]");
  var hidden = form.querySelector('input[name="avatar"]');
  var preview = form.querySelector("[data-avatar-preview]");
  var status = form.querySelector("[data-avatar-status]");
  var remove = form.querySelector("[data-avatar-remove]");
  var SIZE = 256;

  file.addEventListener("change", function () {
    var f = file.files && file.files[0];
    if (!f) return;
    if (!/^image\//.test(f.type)) { status.textContent = "Ce fichier n'est pas une image."; return; }
    status.textContent = "Préparation de la photo…";
    var url = URL.createObjectURL(f);
    var img = new Image();
    img.onload = function () {
      var side = Math.min(img.naturalWidth, img.naturalHeight);
      var canvas = document.createElement("canvas");
      canvas.width = canvas.height = SIZE;
      canvas.getContext("2d").drawImage(
        img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, SIZE, SIZE
      );
      URL.revokeObjectURL(url);
      var data = canvas.toDataURL("image/jpeg", 0.85);
      hidden.value = data;
      preview.innerHTML = "";
      var shown = new Image();
      shown.src = data;
      shown.alt = "";
      preview.appendChild(shown);
      if (remove) remove.checked = false;
      status.textContent = "Photo prête. Appuie sur « Enregistrer » pour la garder.";
    };
    img.onerror = function () { status.textContent = "Impossible de lire cette image. Essaie une autre photo."; };
    img.src = url;
  });
})();
