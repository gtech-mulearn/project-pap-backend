"""One-time codes, sessions, switches and deleting one's details."""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.core import mail
from django.core.management import call_command
from django.db.models import F
from django.test import Client, override_settings

from pap.accounts.tests.staff import make_user, signed_in
from pap.common import probe
from pap.db.models import Reader, ReaderChallenge, ReaderSession
from pap.reader import contacts, service
from pap.reader.management.commands import clean_readers
from pap.reader.tests.helpers import (
    BASE,
    EMAIL,
    PHONE,
    TEXTS,
    ask,
    call,
    confirm,
    data,
    error,
    last_code,
    reader_client,
    send_message,
    switch,
)

pytestmark = [pytest.mark.db, pytest.mark.django_db]
SMS = override_settings(SMS_BACKEND="pap.reader.tests.helpers.sms")


def age(minutes: float) -> None:
    """Make every code that was sent `minutes` older."""
    back = timedelta(minutes=minutes)
    ReaderChallenge.objects.update(
        created_at=F("created_at") - back,
        expires_at=F("expires_at") - back,
    )


def wrong(code: str) -> str:
    return "000000" if code != "000000" else "000001"


# ---------------------------------------------------------------- the happy path


def test_a_code_opens_an_account_and_signs_in() -> None:
    client = Client()
    asked = ask(client)
    assert asked.status_code == 201 and asked["Cache-Control"] == "no-store"
    assert mail.outbox[-1].to == [EMAIL]
    code = last_code()
    assert code not in asked.content.decode() and EMAIL not in asked.content.decode()
    me = data(confirm(client, asked, code))
    assert me["signed_in"] and me["email"] == "a***@example.com" and me["missing"] == []
    cookie = client.cookies["pap_reader"]
    assert cookie["httponly"] and cookie["secure"] and cookie["samesite"] == "Lax"
    assert cookie["path"] == f"{BASE}/"
    reader = Reader.objects.get()
    assert EMAIL not in f"{reader.email_enc}{reader.email_hmac}"
    assert contacts.decrypt(reader.email_enc) == EMAIL
    assert not ReaderSession.objects.filter(token_hash=cookie.value).exists()  # only its hash


def test_the_same_person_comes_back_to_the_same_account() -> None:
    reader_client()
    age(2)
    client = Client()
    asked = ask(client, "  ANU@Example.com ")  # capitals and spaces are the same address
    data(confirm(client, asked, f" {last_code()[:3]} {last_code()[3:]} "))
    assert Reader.objects.count() == 1


def test_gmail_spellings_are_one_person() -> None:
    reader_client("anu.k@gmail.com")
    age(2)
    reader_client("a.nuk+pap@googlemail.com")
    assert Reader.objects.count() == 1


def test_asking_never_tells_whether_an_account_exists() -> None:
    reader_client()
    age(2)
    known, unknown = ask(Client()), ask(Client(), "biju@example.com")
    assert known.status_code == unknown.status_code == 201
    assert known.json()["data"].keys() == unknown.json()["data"].keys()


# ---------------------------------------------------------------- codes that must not work


def test_wrong_codes_run_out() -> None:
    client = Client()
    asked = ask(client)
    code = last_code()
    for left in (4, 3, 2, 1):
        answer = confirm(client, asked, wrong(code))
        assert error(answer) == "code_wrong"
        assert answer.json()["error"]["details"] == {"tries_left": left}
    assert error(confirm(client, asked, wrong(code))) == "code_expired"
    assert error(confirm(client, asked, code)) == "code_expired"  # even the right one now
    assert Reader.objects.count() == 0


def test_a_code_works_once_and_for_ten_minutes() -> None:
    client = Client()
    asked = ask(client)
    code = last_code()
    data(confirm(client, asked, code))
    assert error(confirm(Client(), asked, code)) == "code_expired"
    age(2)
    late = ask(Client())
    code = last_code()
    age(10.1)
    assert error(confirm(Client(), late, code)) == "code_expired"


def test_only_the_newest_code_works() -> None:
    client = Client()
    first = ask(client)
    old = last_code()
    age(2)
    second = ask(client)
    assert error(confirm(client, first, old)) == "code_expired"
    data(confirm(client, second, last_code()))


def test_a_code_is_no_use_for_another_address() -> None:
    ask(Client())
    code = last_code()
    other = ask(Client(), "biju@example.com")
    if last_code() != code:
        assert error(confirm(Client(), other, code)) == "code_wrong"


@pytest.mark.parametrize("body", [{}, {"challenge_id": "x", "code": 5}, {"code": None}])
def test_nonsense_confirmations(body: dict[str, Any]) -> None:
    assert error(call(Client(), "POST", "codes/confirm", body)) == "code_expired"


# ---------------------------------------------------------------- limits


def test_resending_waits_a_minute_and_has_limits() -> None:
    assert ask(Client()).status_code == 201
    soon = ask(Client())
    assert soon.status_code == 429
    assert 0 < soon.json()["error"]["details"]["retry_after_seconds"] <= 60
    for _ in range(4):
        age(2)
        assert ask(Client()).status_code == 201
    age(2)
    assert ask(Client()).status_code == 429  # five in the hour
    assert ask(Client(), "biju@example.com").status_code == 201  # nobody else is held up


@override_settings(READER_DAILY_EMAILS=2)
def test_the_daily_cap_protects_the_bill() -> None:
    assert ask(Client(), "a@example.com").status_code == 201
    assert ask(Client(), "b@example.com").status_code == 201
    assert error(ask(Client(), "c@example.com")) == "daily_limit"


def test_limits_follow_the_readers_address_only_from_our_own_site() -> None:
    from pap.accounts.throttles import client_address

    class Request:
        META = {
            "REMOTE_ADDR": "10.0.0.1",
            "HTTP_X_PAP_CLIENT_ADDRESS": "203.0.113.7",
            "HTTP_X_PAP_PROXY_KEY": "k" * 40,
        }

    assert client_address(Request) == "10.0.0.1"  # no key set here: the header means nothing
    with override_settings(READER_PROXY_KEY="k" * 40):
        assert client_address(Request) == "203.0.113.7"
    with override_settings(READER_PROXY_KEY="z" * 40):
        assert client_address(Request) == "10.0.0.1"


def test_a_failed_email_can_be_tried_again_at_once(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    with override_settings(EMAIL_BACKEND="pap.no.such.Backend"):
        answer = ask(Client())
    assert answer.status_code == 503 and error(answer) == "not_sent"
    assert ReaderChallenge.objects.count() == 0
    assert ask(Client()).status_code == 201
    assert EMAIL not in caplog.text and last_code() not in caplog.text


# ---------------------------------------------------------------- what is typed


@pytest.mark.parametrize(
    "address",
    ["", "anu", "anu@", "a@b", "a..b@example.com", "x@example.com\nBcc: y@example.com", None, 5],
)
def test_bad_addresses(address: Any) -> None:
    assert ask(Client(), address).status_code == 400
    assert mail.outbox == []


def test_consent_language_and_channel_are_checked() -> None:
    for value in (False, None, "true"):
        assert error(ask(Client(), consent=value)) == "consent_needed"
    assert ask(Client(), lang="fr").status_code == 400
    assert ask(Client(), channel="pigeon").status_code == 400
    assert call(Client(), "POST", "codes", ["x"]).status_code == 400


def test_the_malayalam_email() -> None:
    assert ask(Client(), lang="ml").status_code == 201
    assert "കോഡ്" in mail.outbox[-1].body and last_code()


# ---------------------------------------------------------------- switches


@pytest.mark.parametrize(
    ("change", "field"),
    [({"contact": "anu@"}, "contact"), ({"channel": "post"}, "channel"), ({"lang": "fr"}, "lang")],
)
def test_a_refused_field_is_named(change: dict[str, str], field: str) -> None:
    answer = ask(Client(), **change)
    assert answer.status_code == 400
    assert answer.json()["error"]["details"] == {"field": field}


def test_phone_is_off_until_switched_on() -> None:
    settings = data(Client().get(f"{BASE}/settings"))
    assert settings["channels"] == ["email"] and settings["features"]["phone_verification"] is False
    assert error(ask(Client(), PHONE, "phone")) == "channel_off"


@SMS
def test_phone_switched_on_later_is_asked_of_people_already_signed_in() -> None:
    client = reader_client()
    send_message(client)
    switch(phone_verification=True)
    assert data(client.get(f"{BASE}/me"))["missing"] == ["phone"]
    refused = call(
        client, "POST", "messages", {"type": "error", "issue_kind": "other", "text": "x"}
    )
    assert error(refused) == "verification_needed"
    asked = ask(client, PHONE, "phone")
    assert TEXTS[-1][0] == "+919847012345"
    me = data(confirm(client, asked, TEXTS[-1][1]))
    assert me["missing"] == [] and me["verified"] == {"email": True, "phone": True}
    send_message(client)
    reader = Reader.objects.get()
    assert "9847012345" not in str(vars(reader))
    assert error(ask(client, PHONE, "phone")) == "already_verified"


@SMS
def test_one_phone_cannot_serve_two_accounts() -> None:
    switch(phone_verification=True)
    first, second = reader_client(), reader_client("biju@example.com")
    data(confirm(first, ask(first, PHONE, "phone"), TEXTS[-1][1]))
    age(2)
    asked = ask(second, "+91 98470-12345", "phone")  # another spelling, the same phone
    assert error(confirm(second, asked, TEXTS[-1][1])) == "contact_in_use"
    assert data(second.get(f"{BASE}/me"))["missing"] == ["phone"]


@SMS
def test_a_code_for_a_second_contact_works_only_for_that_reader() -> None:
    switch(phone_verification=True)
    owner, thief = reader_client(), reader_client("biju@example.com")
    asked = ask(owner, PHONE, "phone")
    for client in (thief, Client()):
        assert error(confirm(client, asked, TEXTS[-1][1])) == "code_expired"


@SMS
def test_email_switched_off_phone_signs_in() -> None:
    old = reader_client()
    switch(phone_verification=True, email_verification=False)
    assert error(ask(Client(), "new@example.com")) == "channel_off"
    assert data(old.get(f"{BASE}/me"))["missing"] == ["phone"]  # no phone yet: asked for one
    client = Client()
    me = data(confirm(client, ask(client, PHONE, "phone"), TEXTS[-1][1]))
    assert me["email"] is None and me["missing"] == []


def test_both_off_closes_sending_and_never_skips_verification() -> None:
    client = reader_client()
    switch(email_verification=False)
    assert data(Client().get(f"{BASE}/settings"))["open"] is False
    answer = call(client, "POST", "messages", {"type": "error", "issue_kind": "other", "text": "x"})
    assert error(answer) == "sending_closed"


def test_a_code_asked_for_before_the_switch_went_off() -> None:
    client = Client()
    asked = ask(client)
    switch(email_verification=False)
    assert error(confirm(client, asked, last_code())) == "channel_off"


@override_settings(SMS_BACKEND="pap.reader.tests.helpers.broken_sms")
def test_a_text_message_provider_that_is_down(caplog: pytest.LogCaptureFixture) -> None:
    switch(phone_verification=True)
    assert error(ask(Client(), PHONE, "phone")) == "not_sent"
    assert "9847012345" not in caplog.text


@pytest.mark.parametrize("phone", ["12345", "5847012345", "+1 415 555 0100", "९८४७०१२३४५", ""])
@SMS
def test_only_indian_mobiles(phone: str) -> None:
    switch(phone_verification=True)
    assert ask(Client(), phone, "phone").status_code == 400 and TEXTS == []


@override_settings(READER_ENABLED=False)
def test_the_master_switch_closes_every_address() -> None:
    for method, path in (
        ("GET", "settings"),
        ("GET", "me"),
        ("POST", "codes"),
        ("GET", "messages"),
    ):
        assert call(Client(), method, path).status_code == 503, path


# ---------------------------------------------------------------- leaving


def test_signing_out_ends_the_session_on_the_server() -> None:
    client = reader_client()
    token = client.cookies["pap_reader"].value
    call(client, "POST", "sign-out")
    client.cookies["pap_reader"] = token  # a kept copy is worthless
    assert data(client.get(f"{BASE}/me")) == {"signed_in": False}


def test_deleting_an_account_removes_the_address_and_keeps_the_message() -> None:
    client = reader_client()
    send_message(client)
    first = Reader.objects.get()
    data(call(client, "DELETE", "me"))
    gone = Reader.objects.get(id=first.id)
    assert (gone.email_enc, gone.email_hmac, gone.phone_hmac) == (None, None, None)
    assert not ReaderChallenge.objects.exclude(email_enc=None).exists()
    assert data(client.get(f"{BASE}/me"))["signed_in"] is False
    age(2)
    again = reader_client()  # starts afresh: the old messages are not theirs any more
    assert data(again.get(f"{BASE}/messages")) == []
    assert Reader.objects.count() == 2


def test_an_expired_session_is_signed_out() -> None:
    client = reader_client()
    ReaderSession.objects.update(
        created_at=F("created_at") - timedelta(days=40),
        expires_at=F("expires_at") - timedelta(days=31),
    )
    assert data(client.get(f"{BASE}/me")) == {"signed_in": False}
    answer = call(client, "POST", "messages", {"type": "error"})
    assert answer.status_code == 401 and error(answer) == "sign_in_needed"


def test_the_daily_clean_up() -> None:
    reader_client()
    fresh = reader_client("biju@example.com")
    Reader.objects.filter(email_hmac=contacts.contact_hash("email", EMAIL)).update(
        last_used_at=F("last_used_at") - timedelta(days=366)
    )
    age(60 * 24 * 3)
    assert service.clean_up() == {"codes": 2, "sessions": 0, "accounts": 1}
    assert Reader.objects.filter(erased_at=None).count() == 1
    assert data(fresh.get(f"{BASE}/me"))["signed_in"]
    call_command("clean_readers")


def test_a_daily_run_is_noted_only_when_it_worked(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.CLEANER_STAMP_FILE = str(tmp_path / "stamp")
    monkeypatch.setattr("django.db.connections.close_all", lambda: None)
    monkeypatch.setattr(clean_readers, "close_old_connections", lambda: None)

    def broken() -> dict[str, int]:
        raise RuntimeError("the database is away")

    with monkeypatch.context() as patch:
        patch.setattr(clean_readers, "clean_up", broken)
        assert clean_readers.run_once() == 20  # the deploy is waiting for the first run
    assert probe.stamp_age_seconds(settings.CLEANER_STAMP_FILE) is None
    assert clean_readers.run_once() == 24 * 60 * 60
    age_now = probe.stamp_age_seconds(settings.CLEANER_STAMP_FILE)
    assert age_now is not None and age_now < 60
    with monkeypatch.context() as patch:
        patch.setattr(clean_readers, "clean_up", broken)
        assert clean_readers.run_once() == 60 * 60


def test_the_daily_run_cleans_while_the_feature_is_off(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.CLEANER_STAMP_FILE = str(tmp_path / "stamp")
    monkeypatch.setattr("django.db.connections.close_all", lambda: None)
    monkeypatch.setattr(clean_readers, "close_old_connections", lambda: None)
    reader_client()
    Reader.objects.update(last_used_at=F("last_used_at") - timedelta(days=366))
    settings.READER_ENABLED = False
    assert clean_readers.run_once() == 24 * 60 * 60
    assert not Reader.objects.filter(erased_at=None).exists()


def test_the_daily_run_without_a_reader_login(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.CLEANER_STAMP_FILE = str(tmp_path / "stamp")
    monkeypatch.setattr("django.db.connections.close_all", lambda: None)
    monkeypatch.setattr(clean_readers, "close_old_connections", lambda: None)
    settings.READER_DATABASE = "missing"
    assert clean_readers.run_once() == 20  # switched on but not set up: the deploy must stop
    assert probe.stamp_age_seconds(settings.CLEANER_STAMP_FILE) is None
    settings.READER_ENABLED = False
    assert clean_readers.run_once() == 24 * 60 * 60  # no readers here, nothing to clean


# ---------------------------------------------------------------- other sites, other sign-ins


def test_another_site_cannot_use_the_session() -> None:
    client = reader_client()
    evil: dict[str, Any] = {"HTTP_ORIGIN": "https://evil.example"}
    answer = call(client, "POST", "messages", {"type": "error"}, **evil)
    assert answer.status_code == 403 and error(answer) == "origin_not_allowed"
    for path in ("me", "messages", "settings"):
        assert "Access-Control-Allow-Origin" not in client.get(f"{BASE}/{path}", **evil)
    assert "Access-Control-Allow-Origin" not in client.options(f"{BASE}/me", **evil)
    # The public record beside it stays open to every site.
    assert client.get("/api/v1/places", **evil)["Access-Control-Allow-Origin"] == "*"
    form = client.post(f"{BASE}/sign-out", "a=1", content_type="application/x-www-form-urlencoded")
    assert form.status_code in (200, 415)


@override_settings(STAFF_EDITS_ENABLED=True, STAFF_EDIT_DATABASE="default")
def test_reader_and_staff_sign_ins_do_not_mix() -> None:
    reader = reader_client()
    assert reader.get("/staff/v1/reports").status_code == 401
    token = reader.cookies["pap_reader"].value
    assert Client(HTTP_AUTHORIZATION=f"Bearer {token}").get("/staff/v1/reports").status_code == 401
    staff = signed_in(make_user("test.admin"))
    assert data(staff.get(f"{BASE}/me")) == {"signed_in": False}
