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
