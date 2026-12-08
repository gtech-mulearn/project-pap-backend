"""Tests under pap/ use the same pre-built test database as tests/ (see tests/conftest.py)."""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def django_db_setup() -> None:
    """Use the database named in settings as-is (built from database/ beforehand)."""
