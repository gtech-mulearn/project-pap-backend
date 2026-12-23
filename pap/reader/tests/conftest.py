from __future__ import annotations

import pytest
from django.core.cache import cache

from pap.reader.tests import helpers


@pytest.fixture(autouse=True)
def _fresh() -> None:
    cache.clear()
    helpers.TEXTS.clear()
