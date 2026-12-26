"""Du nom tapé librement (« Maman Rachidath ») à l'identifiant (« Maman_Rachidath »)."""

import re
import unicodedata

from .models import User


def has_phone_number(name):
    """Huit chiffres ou plus à la suite, avec ou sans espaces : tout le groupe verrait ce numéro."""
    return re.search(r"(?:\d[\s.\-]?){8}", name or "") is not None


def to_username(name):
    text = unicodedata.normalize("NFKC", name or "").strip()
    return re.sub(r"[^\w.@+-]+", "_", text).strip("_")[:140]


def available_username(name):
    """Identifiant libre tiré du nom, avec un numéro s'il est déjà pris."""
    base = to_username(name)
    if not re.search(r"\w", base.replace("_", "")):
        return ""
    candidate, n = base, 2
    while User.objects.filter(username__iexact=candidate).exists():
        candidate, n = f"{base}_{n}", n + 1
    return candidate
