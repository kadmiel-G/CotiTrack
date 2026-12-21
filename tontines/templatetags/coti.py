from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def money(value, currency=""):
    """10000.00 → « 10 000 XOF » ; garde les centimes seulement s'il y en a."""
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
    return f"{text} {currency}".strip()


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


def _svg(number):
    """Nombre SVG en texte : jamais localisé (« 170,0 » casserait le dessin)."""
    return f"{number:.2f}".rstrip("0").rstrip(".")


@register.inclusion_tag("tontines/_ring.html")
def rotation_ring(members, current=None, done=(), size=280, label=""):
    """Anneau de rotation : un point par membre dans l'ordre de passage.

    members : liste de noms (ordre de passage) ; current : nom du bénéficiaire
    du tour en cours (en or) ; done : noms ayant déjà reçu la cagnotte.
    """
    import math

    if isinstance(members, str):
        members = members.split()
    if isinstance(done, str):
        done = done.split()
    names = [str(m) for m in members]
    count = len(names)
    center = size / 2
    radius = size / 2 - 34
    dot = 21 if count <= 8 else 17 if count <= 14 else 13
    done = {str(d) for d in done}
    seats = []
    for index, name in enumerate(names):
        angle = -math.pi / 2 + 2 * math.pi * index / max(count, 1)
        state = "current" if name == str(current) else "done" if name in done else "upcoming"
        seats.append({
            "x": _svg(center + radius * math.cos(angle)),
            "y": _svg(center + radius * math.sin(angle)),
            "initials": _initials(name),
            "name": name,
            "position": index + 1,
            "state": state,
        })
    return {
        "seats": seats,
        "size": _svg(size),
        "center": _svg(center),
        "radius": _svg(radius),
        "dot": _svg(dot),
        "count": count,
        "current": current,
        "label": label,
        "show_initials": count <= 14,
    }


@register.filter
def names(participations):
    """Participations → noms d'utilisateur, dans l'ordre reçu."""
    return [p.user.username for p in participations]


@register.filter
def beneficiaries(rounds, status="CLOTURE"):
    """Bénéficiaires des tours ayant le statut donné (par défaut : clôturés)."""
    return [r.beneficiary.user.username for r in rounds if r.status == status]


@register.filter
def per_member(price, members):
    """Prix mensuel réparti par membre d'une tontine pleine (arrondi)."""
    try:
        price, members = Decimal(price), Decimal(members)
    except (InvalidOperation, TypeError, ValueError):
        return "—"
    if members <= 0:
        return "—"
    return money(round(price / members))
