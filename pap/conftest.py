"""Tests under pap/ use the same pre-built test database as tests/ (see tests/conftest.py)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from django.test import Client

from pap.api.schema.recorder import Recorder


@pytest.fixture(scope="session")
def django_db_setup() -> None:
    """Use the database named in settings as-is (built from database/ beforehand)."""


@pytest.fixture(scope="session", autouse=True)
def _answers_match_the_openapi_file() -> Iterator[None]:
    """Every answer of the public API that a test gets must fit the published description."""
    recorder = Recorder(learn=bool(os.environ.get("PAP_LEARN_ANSWERS")))
    send = Client.request

    def request(self: Client, **parts: Any) -> Any:
        response = send(self, **parts)
        recorder.see(str(parts.get("REQUEST_METHOD", "GET")), response)
        return response

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Client, "request", request)
        yield
    if recorder.learn:
        recorder.save()
