"""Affichage et lecture des montants, communs aux pages et au journal."""

import re
from decimal import Decimal, InvalidOperation

# Le code ISO reste en base ; à l'écran, on écrit ce que les gens disent.
CURRENCY_LABELS = {"XOF": "FCFA", "XAF": "FCFA"}

_THOUSANDS = re.compile(r"^\d{1,3}([.\s\u00a0\u202f]\d{3})+$")


def format_money(value, currency=""):
    """10000.00, XOF → « 10 000 FCFA » ; garde les centimes seulement s'il y en a."""
    if value in (None, ""):
        return "—"
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return value
    if amount == amount.to_integral_value():
        text = f"{int(amount):,}".replace(",", "\u202f")
    else:
        text = f"{amount:,.2f}".replace(",", "\u202f").replace(".", ",")
    return f"{text} {CURRENCY_LABELS.get(currency, currency)}".strip()


def parse_thousands(value):
    """« 10.000 » ou « 10 000 » → « 10000 ». Laisse le reste intact."""
    text = str(value).strip()
    return re.sub(r"\D", "", text) if _THOUSANDS.match(text) else text
