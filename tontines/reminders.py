"""Messages de relance prêts pour WhatsApp. CotiTrack n'envoie rien lui-même
et ne garde aucun numéro : la personne choisit le contact dans WhatsApp."""

from urllib.parse import quote

from django.utils import timezone
from django.utils.formats import date_format

from .money import format_money


def whatsapp_url(text):
    return "https://wa.me/?text=" + quote(text, safe="")


def _deadline(round_obj):
    day = date_format(round_obj.due_date, "j F")
    if round_obj.due_date < timezone.localdate():
        return f"L'échéance était le {day}."
    return f"L'échéance est le {day}."


def for_round(round_obj, status, sender, url):
    """Relances du tour, ou None si personne n'est à relancer."""
    tontine = round_obj.tontine
    members = []
    for row in status["rows"]:
        user = row["participation"].user
        if row["state"] not in ("unpaid", "partial") or user.pk == sender.pk:
            continue
        if not round_obj.is_open and row["participation"].pk == round_obj.beneficiary_id:
            continue
        amount = format_money(row["remaining"], tontine.currency)
        text = (
            f"Bonjour {user.display_name}, petit rappel pour notre tontine « {tontine.name} » : "
            f"il te reste {amount} à payer pour le tour {round_obj.number}. {_deadline(round_obj)} "
            f"Si c'est déjà fait, déclare-le ici : {url}"
        )
        members.append({
            "user": user, "remaining": row["remaining"],
            "url": None if user.is_guest else whatsapp_url(text),
        })
    if not members:
        return None
    count = len(members)
    waiting = "1 cotisation est encore attendue" if count == 1 else f"{count} cotisations sont encore attendues"
    group = (
        f"Bonjour à tous ! Pour le tour {round_obj.number} de « {tontine.name} », {waiting}. "
        f"{_deadline(round_obj)} Tu as payé ? Déclare-le ici : {url}"
    )
    return {"members": members, "group": whatsapp_url(group)}
