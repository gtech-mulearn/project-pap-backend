import time

import pytest
from django.core.management import CommandError, call_command

from pap.common import health
from pap.common.constants import HEARTBEAT_KEY


def test_live_needs_no_dependencies(client):
    response = client.get("/health/")
    assert response.status_code == 200
    body = response.json()
    assert body["has_error"] is False and body["error"] is None
    assert body["data"] == {"status": "ok"}
    assert "no-cache" in response["Cache-Control"] or "no-store" in response["Cache-Control"]


def test_live_rejects_post(client):
    response = client.post("/health/")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_ready_reports_unavailable_without_leaking_details(client, monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: False)
    response = client.get("/health/ready/")
    assert response.status_code == 503
    body = response.json()
    assert body["has_error"] is True and body["data"] is None
    assert body["error"]["code"] == "unavailable"
    assert body["error"]["details"] == {"checks": {"database": False}}


def test_ready_ok(client, monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: True)
    response = client.get("/health/ready/")
    assert response.status_code == 200
    assert response.json()["data"] == {"status": "ok", "checks": {"database": True}}


@pytest.mark.parametrize("url", ["/console/", "/admin/"])
def test_admin_urls_are_absent(client, url):
    assert client.get(url).status_code == 404


@pytest.mark.db
@pytest.mark.django_db
def test_database_check_against_real_db():
    assert health.check_database() is True


class FakeRedis:
    def __init__(self):
        self.store = {}

    def set(self, key, value, ex=None):
        self.store[key] = value

    def get(self, key):
        return self.store.get(key)


def test_heartbeat_task_makes_beat_healthy(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(health, "redis_client", lambda: fake)
    from pap.common import tasks

    monkeypatch.setattr(tasks, "redis_client", lambda: fake)
    with pytest.raises(CommandError, match="no heartbeat"):
        call_command("healthcheck", "beat")
    tasks.heartbeat()
    call_command("healthcheck", "beat")


def test_the_cleaner_reports_its_last_run(settings, tmp_path, capsys):
    settings.CLEANER_STAMP_FILE = str(tmp_path / "stamp")
    with pytest.raises(CommandError, match="not cleaned yet"):
        call_command("healthcheck", "cleaner")
    health.note_cleaner_run()
    call_command("healthcheck", "cleaner")
    assert "last run 0.0h ago" in capsys.readouterr().out
    (tmp_path / "stamp").write_text(str(time.time() - 27 * 3600))
    with pytest.raises(CommandError, match="last run 27h ago"):
        call_command("healthcheck", "cleaner")


def test_stale_heartbeat_is_unhealthy(monkeypatch):
    fake = FakeRedis()
    fake.set(HEARTBEAT_KEY, str(time.time() - 600))
    monkeypatch.setattr(health, "redis_client", lambda: fake)
    with pytest.raises(CommandError, match="last heartbeat"):
        call_command("healthcheck", "beat")
