"""Outils du profil : numéro de téléphone et photo."""
import base64
import binascii
import re

from django.core.exceptions import ValidationError

# Depuis novembre 2024, les numéros béninois ont 10 chiffres et commencent par 01.
BENIN_CODE = "229"
AVATAR_MAX_BYTES = 150 * 1024
_DATA_URL = re.compile(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)$")
_MAGIC = {
    "jpeg": (b"\xff\xd8\xff",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "webp": (b"RIFF",),
}


def normalize_phone(raw: str) -> str:
    """Ramène un numéro au format international +XXXXXXXX.

    « 01 97 00 00 00 » → +2290197000000 ; « 97 00 00 00 » (ancien format à
    8 chiffres) → +2290197000000 ; « 00229… » ou « +229… » restent tels quels.
    """
    value = re.sub(r"[\s.\-()]", "", raw or "")
    if not value:
        return ""
    if value.startswith("00"):
        value = "+" + value[2:]
    if not value.startswith("+"):
        if re.fullmatch(r"01\d{8}", value):
            value = f"+{BENIN_CODE}{value}"
        elif re.fullmatch(r"\d{8}", value):
            value = f"+{BENIN_CODE}01{value}"
        else:
            raise ValidationError(
                "Numéro non reconnu. Écris-le avec l'indicatif, ex. +229 01 97 00 00 00."
            )
    if not re.fullmatch(r"\+\d{8,15}", value):
        raise ValidationError("Numéro invalide : 8 à 15 chiffres après l'indicatif.")
    if value.startswith(f"+{BENIN_CODE}") and not re.fullmatch(rf"\+{BENIN_CODE}01\d{{8}}", value):
        raise ValidationError("Un numéro béninois a 10 chiffres et commence par 01.")
    return value


def format_phone(value: str) -> str:
    """+2290197000000 → « +229 01 97 00 00 00 » pour l'affichage."""
    m = re.fullmatch(rf"\+{BENIN_CODE}(\d{{2}})(\d{{2}})(\d{{2}})(\d{{2}})(\d{{2}})", value or "")
    return f"+{BENIN_CODE} " + " ".join(m.groups()) if m else value


def validate_avatar(data_url: str) -> str:
    """Vérifie une photo envoyée en data URL (déjà redimensionnée par le navigateur)."""
    m = _DATA_URL.match(data_url or "")
    if not m:
        raise ValidationError("Format de photo non pris en charge (JPEG, PNG ou WebP).")
    try:
        raw = base64.b64decode(m.group(2), validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError("Photo illisible.")
    if len(raw) > AVATAR_MAX_BYTES:
        raise ValidationError("Photo trop lourde. Choisis une image plus petite.")
    if not raw.startswith(_MAGIC[m.group(1)]) or (m.group(1) == "webp" and raw[8:12] != b"WEBP"):
        raise ValidationError("Le fichier ne correspond pas à une image.")
    return data_url
