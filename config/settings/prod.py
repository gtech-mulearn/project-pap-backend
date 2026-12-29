"""Production: HTTPS only, strict security headers. Secrets come only from env / secrets manager."""

from .base import *  # noqa: F403
from .base import DATABASES, NO_JIT, env, env_bool, env_list, with_logins

DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS")  # no default: must be set
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")

if DATABASES:
    DATABASES = with_logins(
        {
            "default": {
                **DATABASES["default"],
                "HOST": env("POSTGRES_HOST"),
                "NAME": env("POSTGRES_DB"),
                "USER": env("POSTGRES_USER"),
                "OPTIONS": {
                    "application_name": "pap",
                    "connect_timeout": 3,
                    "options": NO_JIT,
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
READER_COOKIE_SECURE = True

# Error alerts (optional): nothing is sent unless SENTRY_DSN is set. Sentry is an outside
# company, so a report carries the error and the code line only: no request body, cookies,
# local variables or user, which could hold a reporter's or a staff member's details.
if SENTRY_DSN := env("SENTRY_DSN", ""):
    import sentry_sdk

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        environment=env("SENTRY_ENVIRONMENT", "dev-server"),
        send_default_pii=False,
        include_local_variables=False,
        max_request_body_size="never",
        max_breadcrumbs=0,
        traces_sample_rate=0.0,
    )

# Rate-limit counts (sign-in, reports) are shared by every gunicorn worker in the container
# through a small file cache, so a limit means the same with three workers as with one and
# survives a worker restart. The web container is kept off the Redis (queue) network.
# The folder (made in the Dockerfile) belongs to the app user only: the cache holds pickles.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": env("PAP_CACHE_DIR", "/var/cache/pap"),
        "OPTIONS": {"MAX_ENTRIES": 20_000},
    }
}
