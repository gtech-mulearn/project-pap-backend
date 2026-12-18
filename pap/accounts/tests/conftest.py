from __future__ import annotations

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    """Sign-in throttles count in the cache: every test starts with none used."""
    cache.clear()
