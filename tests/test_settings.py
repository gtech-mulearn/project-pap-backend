from django.conf import settings


def test_migrations_are_disabled_for_every_app():
    assert "auth" in settings.MIGRATION_MODULES
    assert settings.MIGRATION_MODULES["auth"] is None
    assert settings.MIGRATION_MODULES["anything_new"] is None


def test_database_is_postgresql():
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"


def test_django_builtin_model_apps_are_absent():
    builtin_apps = {
        "django.contrib.admin",
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django.contrib.sessions",
    }
    assert builtin_apps.isdisjoint(settings.INSTALLED_APPS)


def test_public_api_uses_json_without_django_auth():
    assert settings.REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"] == [
        "rest_framework.parsers.JSONParser"
    ]
    assert settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] == []


def test_beat_schedules_heartbeat():
    assert settings.CELERY_BEAT_SCHEDULE["pap-heartbeat"]["task"] == "pap.common.tasks.heartbeat"
