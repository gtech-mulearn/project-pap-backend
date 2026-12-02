"""Shared pytest fixtures.

The test database is built from the SQL files. CI uses the schema tools on a disposable
instance, and local developers load database/dev.sql into pap_test through the PostgreSQL GUI.
Pytest-django uses the existing test database and rolls each test transaction back.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TOOLS_DIR = Path(__file__).resolve().parent.parent / "database" / "tools"
sys.path.insert(0, str(TOOLS_DIR))


@pytest.fixture(scope="session")
def django_db_setup() -> None:
    """Use the database named in settings as-is (built from database/ beforehand)."""
