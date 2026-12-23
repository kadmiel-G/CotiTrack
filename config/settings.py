"""
Configuration Django de CotiTrack.

Toutes les valeurs sensibles ou propres à un environnement sont lues
depuis les variables d'environnement (fichier .env à la racine en local).
Voir .env.example pour la liste complète.
"""

import os
from urllib.parse import unquote, urlsplit
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


DEBUG = env_bool("DJANGO_DEBUG", default=False)

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        # Clé de secours réservée au développement local.
        SECRET_KEY = "dev-only-insecure-key-change-me"
    else:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY doit être défini quand DJANGO_DEBUG est désactivé."
        )

ALLOWED_HOSTS = env_list(
    "DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else ""
)
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

# Render fournit le nom d'hôte public du service (ex. cotitrack-web.onrender.com).
RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME")
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_EXTERNAL_HOSTNAME}")


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    # Connexion avec Google et Apple (voir accounts/social.py).
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "allauth.socialaccount.providers.apple",
    "accounts",
    "tontines",
    "billing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


def database_from_env():
    """DATABASE_URL (Render, Railway...) en priorité, sinon les variables DB_*."""
    url = os.getenv("DATABASE_URL")
    if url:
        parts = urlsplit(url)
        if parts.scheme not in ("postgres", "postgresql"):
            raise ImproperlyConfigured("DATABASE_URL doit être une URL postgresql://")
        return {
            "NAME": unquote(parts.path.lstrip("/")),
            "USER": unquote(parts.username or ""),
            "PASSWORD": unquote(parts.password or ""),
            "HOST": parts.hostname or "localhost",
            "PORT": str(parts.port or 5432),
        }
    return {
        "NAME": os.getenv("DB_NAME"),
        "USER": os.getenv("DB_USER"),
        "PASSWORD": os.getenv("DB_PASSWORD"),
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "5432"),
    }


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        **database_from_env(),
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
    }
}


AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

AUTH_USER_MODEL = "accounts.User"

# Connexion avec le nom d'utilisateur ou l'adresse e-mail. ModelBackend reste
# dans la liste pour que les sessions déjà ouvertes restent valides.
AUTHENTICATION_BACKENDS = [
    "accounts.backends.UsernameOrEmailBackend",
    "django.contrib.auth.backends.ModelBackend",
]

# « Rester connecté sur cet appareil » : durée maximale de la session quand la
# case est cochée (48 heures), qu'on utilise l'app ou non pendant ce temps.
REMEMBER_ME_HOURS = int(os.getenv("REMEMBER_ME_HOURS", "48"))
# Même plafond pour toutes les sessions, case cochée ou non.
SESSION_COOKIE_AGE = REMEMBER_ME_HOURS * 3600

# E-mails (mot de passe oublié). Sans EMAIL_HOST, l'envoi est désactivé
# en production ; en local (DEBUG), les e-mails s'affichent dans la console.
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "CotiTrack <no-reply@cotitrack.app>")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_ENABLED = True
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
    EMAIL_ENABLED = DEBUG
# Numéro WhatsApp d'aide (format international, ex. 2290197000000), affiché sur
# « Mot de passe oublié ». Vide : aucun lien.
SUPPORT_WHATSAPP = "".join(c for c in os.getenv("SUPPORT_WHATSAPP", "") if c.isdigit())

# Inscription et connexion avec Google ou Apple. Un bouton n'apparaît que si
# toutes ses clés sont renseignées (voir DEPLOIEMENT.md).
def social_providers_from_env():
    providers = {}
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    if client_id and secret:
        providers["google"] = {
            "APPS": [{"client_id": client_id, "secret": secret, "key": ""}],
            "SCOPE": ["profile", "email"],
            # Laisse choisir le compte : un téléphone est souvent partagé.
            "AUTH_PARAMS": {"prompt": "select_account"},
            "OAUTH_PKCE_ENABLED": True,
        }
    services_id = os.getenv("APPLE_SERVICES_ID", "").strip()
    team_id = os.getenv("APPLE_TEAM_ID", "").strip()
    key_id = os.getenv("APPLE_KEY_ID", "").strip()
    # Contenu du fichier .p8 ; les retours à la ligne peuvent être écrits « \n ».
    private_key = os.getenv("APPLE_PRIVATE_KEY", "").replace("\\n", "\n").strip()
    if services_id and team_id and key_id and private_key:
        providers["apple"] = {
            "APPS": [{
                "client_id": services_id,
                "secret": key_id,
                "key": team_id,
                "settings": {"certificate_key": private_key},
            }],
        }
    return providers


SOCIALACCOUNT_PROVIDERS = social_providers_from_env()
SOCIALACCOUNT_ADAPTER = "accounts.social.SocialAdapter"
ACCOUNT_ADAPTER = "accounts.social.AccountAdapter"
SOCIALACCOUNT_QUERY_EMAIL = True
# Google et Apple ont déjà vérifié l'adresse : aucun e-mail à envoyer.
ACCOUNT_EMAIL_VERIFICATION = "none"
SOCIALACCOUNT_EMAIL_VERIFICATION = "none"

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "dashboard"
LOGOUT_REDIRECT_URL = "home"


LANGUAGE_CODE = "fr-fr"
# Heure du Bénin (UTC+1), la même que Lagos.
TIME_ZONE = os.getenv("DJANGO_TIME_ZONE", "Africa/Lagos")
USE_I18N = True
# Quelques messages de Django réécrits pour tutoyer.
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_TZ = True


STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# Abonnements : le paiement passe par l'API NestJS (module de paiement).
# JWT_SECRET est le même secret que celui de l'API ; il signe le jeton qui
# fixe la formule et le montant d'un paiement. Sans ces deux valeurs, la page
# des formules indique que le paiement n'est pas encore disponible.
JWT_SECRET = os.getenv("JWT_SECRET", "")
PAYMENTS_API_URL = os.getenv("PAYMENTS_API_URL", "").rstrip("/")


# Sécurité en production
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS", "3600"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.getenv("DJANGO_LOG_LEVEL", "INFO")},
}
