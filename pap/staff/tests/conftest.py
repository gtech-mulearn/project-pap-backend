"""Every staff address needs a signed-in person: the staff tests' `client` is a signed-in
admin (who may do everything, in every state). Role and scope limits are tested in
test_permissions.py and pap/accounts/tests/."""

from __future__ import annotations

import pytest
from django.test import Client

from pap.accounts.tests.staff import make_user, signed_in

ADMIN = "test.admin"


@pytest.fixture
def client(db: None) -> Client:
    return signed_in(make_user(ADMIN))
