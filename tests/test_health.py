import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from celery.signals import heartbeat_sent

from pap.common import health, probe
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


@pytest.fixture
def fake_redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr("redis.Redis.from_url", lambda *args, **kwargs: fake)
    return fake


def test_heartbeat_task_makes_beat_healthy(fake_redis, capsys):
    from pap.common import tasks

    assert probe.main(["beat"]) == 1
    assert "no heartbeat" in capsys.readouterr().err
    tasks.heartbeat()
    assert probe.main(["beat"]) == 0


def test_stale_heartbeat_is_unhealthy(fake_redis, capsys):
    fake_redis.set(HEARTBEAT_KEY, str(time.time() - 600))
    assert probe.main(["beat"]) == 1
    assert "last heartbeat 600s ago" in capsys.readouterr().err


def test_beat_is_unhealthy_when_redis_is_away(monkeypatch, capsys):
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    assert probe.main(["beat"]) == 1
    assert "Redis does not answer" in capsys.readouterr().err


def test_the_cleaner_reports_its_last_run(settings, monkeypatch, tmp_path, capsys):
    stamp = tmp_path / "stamp"
    settings.CLEANER_STAMP_FILE = str(stamp)
    monkeypatch.setenv("PAP_CLEANER_STAMP_FILE", str(stamp))
    assert probe.main(["cleaner"]) == 1
    assert "not cleaned yet" in capsys.readouterr().err
    health.note_cleaner_run()
    assert probe.main(["cleaner"]) == 0
    assert "last run 0.0h ago" in capsys.readouterr().out
    stamp.write_text(str(time.time() - 27 * 3600))
    assert probe.main(["cleaner"]) == 1
    assert "last run 27h ago" in capsys.readouterr().err


def test_the_worker_shows_it_is_alive(monkeypatch, tmp_path, capsys):
    from config import celery

    stamp = tmp_path / "worker"
    monkeypatch.setattr(celery, "WORKER_STAMP_FILE", str(stamp))
    monkeypatch.setattr(probe, "WORKER_STAMP_FILE", str(stamp))
    assert probe.main(["worker"]) == 1
    heartbeat_sent.send(sender=None)
    assert probe.main(["worker"]) == 0
    stamp.write_text(str(time.time() - 90))
    assert probe.main(["worker"]) == 1
    assert "last sign of life 90s ago" in capsys.readouterr().err


@pytest.mark.parametrize(("status", "code"), [(200, 0), (503, 1)])
def test_the_web_check_follows_the_ready_answer(monkeypatch, status, code):
    class Answer(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(status if self.path == "/health/ready/" else 404)
            self.end_headers()

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Answer) as server:
        monkeypatch.setattr(probe, "WEB_ADDRESS", server.server_address)
        Thread(target=server.handle_request, daemon=True).start()
        assert probe.main(["web"]) == code
    assert probe.main(["web"]) == 1  # nothing listens any more


def test_an_unknown_check_is_refused():
    assert probe.main([]) == 1
    assert probe.main(["database"]) == 1


def test_the_checks_do_not_load_the_application():
    """Docker runs them all day: loading Django or Celery each time kept the server busy."""
    code = (
        "import sys, pap.common.probe, redis; "
        "print([m for m in ('django', 'celery', 'rest_framework') if m in sys.modules])"
    )
    done = subprocess.run(  # noqa: S603  # our own fixed code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"
