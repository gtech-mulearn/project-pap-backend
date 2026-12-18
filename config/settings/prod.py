"""Production: HTTPS only, strict security headers. Secrets come only from env / secrets manager."""

from .base import *  # noqa: F403
from .base import DATABASES, env, env_bool, env_list, with_importer

DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")  # no default: must be set
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")

if DATABASES:
    DATABASES = with_importer(
        {
            "default": {
                **DATABASES["default"],
                "HOST": env("POSTGRES_HOST"),
                "NAME": env("POSTGRES_DB"),
                "USER": env("POSTGRES_USER"),
                "OPTIONS": {
                    "application_name": "pap",
                    "connect_timeout": 3,
                    "sslmode": "verify-full",
                    "sslrootcert": env("POSTGRES_SSLROOTCERT"),
                },
            }
        }
    )

# TLS terminates at the CDN / reverse proxy in front of the app.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
SECURE_REDIRECT_EXEMPT = [r"^health/"]  # internal health probes come over plain HTTP
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# The sign-in refresh cookie never travels over plain HTTP, whatever the environment says.
AUTH_COOKIE_SECURE = True
