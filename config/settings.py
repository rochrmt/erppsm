"""
Paramètres Django de l'ERP du Ministère de la Santé et de la Population (RCA).

Toute la configuration sensible passe par des variables d'environnement
(voir .env.example). Aucun secret n'est écrit dans le code.
"""
from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    DJANGO_CSRF_TRUSTED_ORIGINS=(list, []),
    CORS_ALLOWED_ORIGINS=(list, []),
    JWT_ACCESS_MINUTES=(int, 30),
    JWT_REFRESH_DAYS=(int, 1),
    USE_X_ACCEL_REDIRECT=(bool, False),
    SECURE_SSL_REDIRECT=(bool, False),
    SESSION_COOKIE_SECURE=(bool, True),
    CSRF_COOKIE_SECURE=(bool, True),
    MAX_UPLOAD_MB=(int, 25),
)
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Tiers
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    # Applications ERP MSP
    "apps.core",
    "apps.comptes",
    "apps.gec",
    "apps.parapheur",
    "apps.rh",
    "apps.logistique",
    "apps.parc",
    "apps.collaboration",
    "apps.notifications",
    "apps.alfresco",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

# --- Base de données : PostgreSQL ---------------------------------------
DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["CONN_MAX_AGE"] = 60
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

AUTH_USER_MODEL = "comptes.Utilisateur"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Africa/Bangui"
USE_I18N = True
USE_TZ = True

# --- Fichiers ------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
MAX_UPLOAD_MB = env("MAX_UPLOAD_MB")
DATA_UPLOAD_MAX_MEMORY_SIZE = MAX_UPLOAD_MB * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
# Si vrai, les téléchargements sont servis par Nginx (X-Accel-Redirect) après contrôle des droits par Django.
USE_X_ACCEL_REDIRECT = env("USE_X_ACCEL_REDIRECT")

# --- API -----------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.Pagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {"anon": "60/hour", "user": "5000/hour", "verification": "120/hour", "connexion": "20/hour"},
    "EXCEPTION_HANDLER": "apps.core.exceptions.gestionnaire_exceptions",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env("JWT_ACCESS_MINUTES")),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env("JWT_REFRESH_DAYS")),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "API ERP MSP",
    "DESCRIPTION": "API de l'ERP du Ministère de la Santé et de la Population (République centrafricaine).",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}

CORS_ALLOWED_ORIGINS = env("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS = True
CORS_EXPOSE_HEADERS = ["Content-Disposition", "X-Emplacement"]

# --- Paramètres métier -----------------------------------------------------
# Adresse publique de la page de vérification : le QR code encode {VERIFICATION_BASE_URL}{code}
VERIFICATION_BASE_URL = env("VERIFICATION_BASE_URL", default="https://erp.example.org/verifier/")
# Serveur Jitsi Meet du Ministère (ou meet.jit.si en attendant l'installation)
JITSI_BASE_URL = env("JITSI_BASE_URL", default="https://meet.jit.si/")
# Si vrai, Django sert aussi l'application web (frontend/index.html) : utile sans Nginx ou pour les tests
SERVIR_FRONTEND = env.bool("SERVIR_FRONTEND", default=False)
FRONTEND_DIR = BASE_DIR / "frontend"
# Article de stock utilisé pour les bons de carburant
CODE_ARTICLE_CARBURANT = env("CODE_ARTICLE_CARBURANT", default="LOG-004")

# --- Sécurité en production -----------------------------------------------
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env("SECURE_SSL_REDIRECT")
    SESSION_COOKIE_SECURE = env("SESSION_COOKIE_SECURE")
    CSRF_COOKIE_SECURE = env("CSRF_COOKIE_SECURE")
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
    SECURE_REFERRER_POLICY = "same-origin"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{asctime} {levelname} {name} {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", default="INFO")},
    "loggers": {"django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False}},
}


# ---------- Notifications par e-mail ----------
# Adresse de l'application, utilisée pour les liens dans les e-mails
URL_APPLICATION = env("URL_APPLICATION", default=VERIFICATION_BASE_URL.split("/verifier/")[0] + "/")
NOTIFICATIONS_EMAIL = env.bool("NOTIFICATIONS_EMAIL", default=True)
NOTIFICATIONS_APP = env.bool("NOTIFICATIONS_APP", default=True)  # notifications dans l'application (cloche)
EMAIL_ENVOI_IMMEDIAT = env.bool("EMAIL_ENVOI_IMMEDIAT", default=True)  # sinon : envoi par le planificateur seulement
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.smtp.EmailBackend" if env("EMAIL_HOST", default="")
                    else "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=20)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="ERP MSP <no-reply@sante.gouv.cf>")

# ---------- GED Alfresco ----------
# Serveur Alfresco (API REST v1, authentification Basic) et compte de service qui dépose les documents signés
ALFRESCO_URL = env("ALFRESCO_URL", default="").rstrip("/")
ALFRESCO_UTILISATEUR = env("ALFRESCO_UTILISATEUR", default="")
ALFRESCO_MOT_DE_PASSE = env("ALFRESCO_MOT_DE_PASSE", default="")
# Alfresco Workspace affiché dans le module « GED Alfresco » de l'ERP
ALFRESCO_WORKSPACE_URL = env("ALFRESCO_WORKSPACE_URL", default=(ALFRESCO_URL + "/") if ALFRESCO_URL else "")
# Classement : site (créé s'il n'existe pas) › [dossier facultatif] › service › année
ALFRESCO_SITE = env("ALFRESCO_SITE", default="erp-msp")
ALFRESCO_SITE_TITRE = env("ALFRESCO_SITE_TITRE", default="ERP MSP")
ALFRESCO_DOSSIER = env("ALFRESCO_DOSSIER", default="")
ALFRESCO_ARCHIVAGE = env.bool("ALFRESCO_ARCHIVAGE", default=True)
ALFRESCO_DELAI = env.int("ALFRESCO_DELAI", default=60)  # secondes

# ---------- Ressources humaines ----------
RH_AGE_RETRAITE = env.int("RH_AGE_RETRAITE", default=60)
RH_JOURS_CONGE_ANNUEL = env.int("RH_JOURS_CONGE_ANNUEL", default=30)
RH_ALERTE_CONTRAT_JOURS = env.int("RH_ALERTE_CONTRAT_JOURS", default=60)
