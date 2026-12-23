"""
Limite les essais de mot de passe et de code de secours.

Les compteurs sont en base, donc communs aux processus du site et à l'API
(backend/src/auth/login-throttle.ts applique les mêmes règles sur la même table).
"""

import hashlib

from django.db import connection

from .names import to_username

WINDOW_MINUTES = 15
# Une personne depuis un même réseau, un compte visé de partout, un réseau entier
# (large : beaucoup d'abonnés mobiles partagent une même adresse).
LIMIT_PAIR, LIMIT_IDENTITY, LIMIT_IP = 8, 30, 100

TOO_MANY = f"Trop d'essais. Attends {WINDOW_MINUTES} minutes avant de réessayer."


def client_ip(request):
    if request is None:
        return ""
    # Render passe par Cloudflare, qui fixe lui-même CF-Connecting-IP.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0]
    return (request.META.get("HTTP_CF_CONNECTING_IP") or forwarded or request.META.get("REMOTE_ADDR") or "").strip()


def _keys(scope, identity, ip):
    identity = to_username(identity).lower()
    rows = [(f"{scope}|id|{identity}", LIMIT_IDENTITY)]
    if ip:
        rows += [(f"{scope}|pair|{identity}|{ip}", LIMIT_PAIR), (f"{scope}|ip|{ip}", LIMIT_IP)]
    # Haché : la table ne garde ni nom ni adresse IP en clair.
    return [(hashlib.sha256(key.encode()).hexdigest(), limit) for key, limit in rows]


def allow(scope, identity, ip):
    """Compte un essai AVANT la vérification ; faux si une limite est dépassée."""
    allowed = True
    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM accounts_loginattempt WHERE started_at < now() - make_interval(mins => %s)",
            [WINDOW_MINUTES],
        )
        # Ordre fixe des clés : pas d'interblocage entre deux essais simultanés.
        for key, limit in sorted(_keys(scope, identity, ip)):
            cursor.execute(
                "INSERT INTO accounts_loginattempt (key, count, started_at) VALUES (%s, 1, now()) "
                "ON CONFLICT (key) DO UPDATE SET count = accounts_loginattempt.count + 1 RETURNING count",
                [key],
            )
            allowed = cursor.fetchone()[0] <= limit and allowed
    return allowed


def is_blocked(scope, identity, ip):
    from .models import LoginAttempt

    keys = dict(_keys(scope, identity, ip))
    return any(row.count > keys[row.key] for row in LoginAttempt.objects.filter(key__in=keys))


def succeeded(scope, identity, ip):
    """Un essai réussi remet à zéro les compteurs de cette personne."""
    from django.db.models import F

    from .models import LoginAttempt

    keys = _keys(scope, identity, ip)
    LoginAttempt.objects.filter(key__in=[key for key, _ in keys[:2]]).delete()
    LoginAttempt.objects.filter(key__in=[key for key, _ in keys[2:]]).update(count=F("count") - 1)
