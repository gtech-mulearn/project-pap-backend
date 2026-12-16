"""Staff email hashes: one fixed form, so the sheet and the account always agree."""

from __future__ import annotations

import hashlib

import pytest

from pap.util.emails import email_sha256, is_email, normalise


def test_the_hash_is_sha256_of_the_trimmed_lower_case_address() -> None:
    expected = hashlib.sha256(b"checker@example.org").hexdigest()
    assert email_sha256("checker@example.org") == expected
    assert email_sha256("  Checker@Example.ORG\t") == expected
    assert normalise(" A@B.ORG ") == "a@b.org"


@pytest.mark.parametrize("value", ["a@example.org", "first.last+pap@mail.example.co.in"])
def test_addresses(value: str) -> None:
    assert is_email(value)


@pytest.mark.parametrize("value", ["checker", "a@b", "a@example.org, b@example.org", "@x.org"])
def test_not_addresses(value: str) -> None:
    assert not is_email(value)
