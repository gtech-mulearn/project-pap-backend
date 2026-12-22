import re
from pathlib import Path

import pytest
from django.conf import settings
from django.db import connection


def test_migrations_are_disabled_for_every_app():
    assert "auth" in settings.MIGRATION_MODULES
    assert settings.MIGRATION_MODULES["auth"] is None
    assert settings.MIGRATION_MODULES["anything_new"] is None


def test_database_is_postgresql():
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql"


def test_django_builtin_model_apps_are_absent():
    # auth and contenttypes are installed only because djangorestframework-simplejwt
    # imports their models; staff accounts live in "user" and user_credential.
    assert {"django.contrib.admin", "django.contrib.sessions"}.isdisjoint(settings.INSTALLED_APPS)


DJANGO_TABLES = (
    "auth_user",
    "auth_group",
    "auth_permission",
    "auth_group_permissions",
    "auth_user_groups",
    "auth_user_user_permissions",
    "django_content_type",
    "django_migrations",
    "django_session",
    "django_admin_log",
)


@pytest.mark.django_db
def test_django_auth_tables_are_never_created():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tablename FROM pg_tables WHERE tablename = ANY(%s)", [list(DJANGO_TABLES)]
        )
        assert cursor.fetchall() == []


def test_public_api_uses_json_without_django_auth():
    assert settings.REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"] == [
        "rest_framework.parsers.JSONParser"
    ]
    assert settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"] == []


def test_beat_schedules_heartbeat():
    assert settings.CELERY_BEAT_SCHEDULE["pap-heartbeat"]["task"] == "pap.common.tasks.heartbeat"


def test_only_the_dev_server_deploy_may_skip_the_unit_tests():
    """Issue #51: a staging or production workflow copied from the dev one must run them."""
    folder = Path(settings.BASE_DIR) / ".github" / "workflows"
    skipping = {
        path.name
        for path in folder.glob("*.y*ml")
        if re.search(
            r"^[ \t]*skip-unit-tests:[ \t]*(?!false\b)\S", path.read_text("utf-8"), re.MULTILINE
        )
    }
    assert skipping <= {"deploy-dev-server.yml"}
