from decimal import Decimal, InvalidOperation

from django import template
from django.templatetags.static import static
from django.utils.html import format_html, format_html_join

from accounts import faces
from accounts.models import User
from tontines.models import Tontine
from tontines.money import format_money

register = template.Library()


@register.filter
def money(value, currency=""):
    """10000.00 → « 10 000 FCFA »."""
    return format_money(value, currency)


@register.filter
def percent(part, total):
    try:
        part, total = Decimal(part), Decimal(total)
    except (InvalidOperation, TypeError, ValueError):
        return 0
    if total <= 0:
        return 0
    return min(100, int(part * 100 / total))


def _initials(name):
    parts = [p for p in str(name).replace("_", " ").replace(".", " ").split() if p]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][0] + parts[1][0]).upper()


@register.filter
def initials(user):
    return _initials(user.display_name)


@register.simple_tag
def unread_notifications(user):
    from tontines.notifications import unread_count

    return unread_count(user)


@register.simple_tag
def has_business(user):
    """Le menu ne propose l'espace entreprise qu'à qui gère un groupe de travail."""
    from tontines.business import business_tontines

    return business_tontines(user).exists()


# --- Visages et ruche --------------------------------------------------------

@register.simple_tag
def face(portrait):
    """Un modèle ou un visage composé. Décoratif : le nom est toujours écrit à côté."""
    parts = faces.decode(portrait)
    if parts:
        return format_html('<span class="hex face">{}</span>', composed_face(parts))
    return format_html(
        '<span class="hex face"><svg viewBox="0 0 100 116" aria-hidden="true"><use href="{}#{}"/></svg></span>',
        static("img/portraits.svg"), portrait,
    )


@register.simple_tag
def initials_face(user):
    return format_html(
        '<span class="hex face face-{}" aria-hidden="true">{}</span>',
        (user.pk or 0) % 4, _initials(user.display_name),
    )


@register.simple_tag
def composed_face(parts):
    """Le dessin seul d'un visage composé, pièce par pièce."""
    sprite = static("img/visage.svg")
    return format_html(
        '<svg viewBox="0 0 100 116" aria-hidden="true">{}</svg>',
        format_html_join("", '<use href="{}#{}" color="{}"/>', (
            (sprite, symbol, color or "currentColor") for symbol, color in faces.layers(parts)
        )),
    )


@register.simple_tag
def preset_face(name):
    return format_html('<span class="hex face">{}</span>', composed_face(faces.parts_of(name)))


@register.simple_tag
def user_face(user):
    """Le visage choisi par la personne, sinon ses initiales."""
    return face(user.portrait) if user.portrait else initials_face(user)


@register.simple_tag
def group_types():
    """Types de groupe avec deux visages pour les illustrer."""
    faces = {
        "AMIS": ("tresses", "afro"), "MARCHE": ("foulard", "carre"),
        "FAMILLE": ("voile", "kufi"), "TRAVAIL": ("lunettes", "barbe"),
    }
    return [
        {"value": value, "label": label, "faces": faces[value]}
        for value, label in Tontine.GroupType.choices
    ]


HIVE_LABELS = {
    "paid": "payé", "pending": "à confirmer", "partial": "incomplet",
    "unpaid": "pas encore", "late": "en retard", "none": "",
}
# Cellules autour du centre : (décalage en largeur, rangée), dans le sens de lecture.
_NW, _NE, _W, _E, _SW, _SE = (0.5, 0), (1.5, 0), (0, 1), (2, 1), (0.5, 2), (1.5, 2)
_FLOWER = {
    # Un ou deux membres : une seule rangée, le centre est entre eux.
    1: [(2, 0)], 2: [(0, 0), (2, 0)], 3: [_NW, _E, _SW], 4: [_NW, _NE, _SW, _SE],
    5: [_NW, _NE, _E, _SW, _SE], 6: [_NW, _NE, _W, _E, _SW, _SE],
}
HIVE_MAX = 23


def _rows(count):
    """Grands groupes : rangées de 5 puis 4 cellules, en quinconce."""
    places, row = [], 0
    while len(places) < count:
        width, shift = (5, 0) if row % 2 == 0 else (4, 0.5)
        places += [(shift + col, row) for col in range(width)]
        row += 1
    return places[:count]


@register.inclusion_tag("tontines/_hive.html")
def hive(participations, status=None, beneficiary=None, currency=""):
    """La ruche : une cellule par membre, bordée selon l'état de sa cotisation."""
    participations = list(participations)
    states = {}
    if status:
        for row in status["rows"]:
            state = row["state"]
            if status["is_late"] and state in ("unpaid", "partial"):
                state = "late"
            states[row["participation"].pk] = state
    count = len(participations)
    flower = count <= 6
    shown = participations if count <= HIVE_MAX + 1 else participations[:HIVE_MAX]
    extra = count - len(shown)
    places = _FLOWER.get(count, []) if flower else _rows(len(shown) + bool(extra))
    cells = [
        {
            "user": p.user, "state": states.get(p.pk, "none"),
            "label": HIVE_LABELS[states.get(p.pk, "none")],
            "receives": beneficiary is not None and p.pk == beneficiary.pk,
            # En texte : un nombre serait écrit « 0,5 » en français et casserait le style.
            "x": str(x), "y": str(y),
        }
        for p, (x, y) in zip(shown, places)
    ]
    last = places[-1] if places else (0, 0)
    return {
        "cells": cells, "count": count, "flower": flower, "extra": extra,
        "extra_x": str(last[0]), "extra_y": str(last[1]),
        "rows": (3 if count > 2 else 1) if flower else last[1] + 1,
        "center_row": 1 if count > 2 else 0,
        "status": status, "beneficiary": beneficiary, "currency": currency,
        "present": [s for s in ("paid", "pending", "partial", "unpaid", "late") if s in states.values()],
        "labels": HIVE_LABELS,
    }


@register.inclusion_tag("tontines/_hive.html")
def example_hive():
    """Une ruche d'exemple pour la page d'accueil. Aucun vrai membre."""
    people = [
        ("Grâce", "tresses", "paid"), ("Awa", "foulard", "paid"), ("Mariam", "voile", "paid"),
        ("Fatou", "afro", "pending"), ("Yao", "barbe", "paid"), ("Sènami", "lunettes", "unpaid"),
    ]
    cells = [
        {
            "user": User(username=name, portrait=portrait), "state": state,
            "label": HIVE_LABELS[state], "receives": name == "Awa", "x": str(x), "y": str(y),
        }
        for (name, portrait, state), (x, y) in zip(people, _FLOWER[6])
    ]
    return {
        "cells": cells, "count": 6, "flower": True, "extra": 0, "rows": 3, "center_row": 1,
        "status": {"collected": 40000, "expected": 60000}, "currency": "XOF",
        "present": ["paid", "pending", "unpaid"],
    }
