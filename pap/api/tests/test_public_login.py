"""The public pages work with the public database login, not only with the tests' superuser.

The other tests connect as a login that may read everything, so a table a page reads without a
grant for `pap_read` passes there and answers 500 on the server (alter 0024)."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.core.cache import cache
from django.db import connection
from django.test import Client

from pap.api.tests import pages
from pap.api.tests.test_link_only_sources import crawl

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def test_every_public_page_answers_as_pap_read(tmp_path: Path, client: Client) -> None:
    cache.clear()
    pages.load(tmp_path, pages.rows())
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL ROLE pap_read")
    client.raise_request_exception = False
    try:
        found = crawl(client)
        for path in (
            "affidavits",
            "contests",
            "loans",
            "observations",
            "contributions",
            "works/departments",
            "releases",
            "schema",
            'reconcile?queries={"q0":{"query":"Test"}}',
            'reconcile?queries={"q0":{"query":"ac:77"}}',
        ):
            response = client.get(f"/api/v1/{path}")
            assert response.status_code in (200, 400), (path, response.content)
    finally:
        if not connection.needs_rollback:
            with connection.cursor() as cursor:
                cursor.execute("RESET ROLE")
    assert found["people"]["data"] and found["promises"]["data"] and found["manifestos"]["data"]
