from django import template
from django.conf import settings

register = template.Library()

# Google refuse la connexion dans ces navigateurs intégrés (erreur « disallowed_useragent »).
IN_APP_BROWSERS = ("FBAN", "FBAV", "Instagram", "; wv)")


@register.inclusion_tag("accounts/_social_buttons.html", takes_context=True)
def social_buttons(context):
    """Boutons Google et Apple, seulement ceux dont les clés sont renseignées."""
    request = context["request"]
    providers = settings.SOCIALACCOUNT_PROVIDERS
    agent = request.META.get("HTTP_USER_AGENT", "")
    return {
        "google": "google" in providers and not any(mark in agent for mark in IN_APP_BROWSERS),
        "apple": "apple" in providers,
        "next": request.POST.get("next") or request.GET.get("next", ""),
        "csrf_token": context.get("csrf_token"),
    }
