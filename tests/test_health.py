import time

import pytest
from django.core.management import CommandError, call_command

from pap.common import health


def test_live_needs_no_dependencies(client):
    response = client.get("/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_live_rejects_post(client):
    assert client.post("/health/").status_code == 405


def test_ready_reports_unavailable_without_leaking_details(client, monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: False)
    response = client.get("/health/ready/")
    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "checks": {"database": False},
    }


def test_ready_ok(client, monkeypatch):
    monkeypatch.setattr(health, "check_database", lambda: True)
    response = client.get("/health/ready/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": True}}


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


def test_stale_heartbeat_is_unhealthy(monkeypatch):
    fake = FakeRedis()
    fake.set(health.HEARTBEAT_KEY, str(time.time() - 600))
    monkeypatch.setattr(health, "redis_client", lambda: fake)
    with pytest.raises(CommandError, match="last heartbeat"):
        call_command("healthcheck", "beat")
