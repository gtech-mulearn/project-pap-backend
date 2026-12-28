"""Reader accounts: one-time codes, sessions and deleting one's details.

There is no separate sign-up. A person asks for a code, proves they got it, and is signed in;
an unknown address opens an account at that moment. So nothing said before the code is proved
tells whether an address has an account.

When a second contact is switched on later (say, phone), a signed-in reader lacks it: `missing`
names it, sending is refused until it is proved, and proving it uses the same two calls.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from pap.db.models import Reader, ReaderChallenge, ReaderSession, WorkRating
from pap.reader import contacts, messages, switches
from pap.reader.constants import (
    CHALLENGE_KEEP_DAYS,
    CHANNEL_EMAIL,
    CHANNELS,
    CODE_DIGITS,
    CODE_MINUTES,
    CODE_TRIES,
    CODES_PER_DAY,
    CODES_PER_HOUR,
    CONSENT_VERSION,
    RESEND_SECONDS,
    SESSION_DAYS,
    UNUSED_DAYS,
)
from pap.shared.constants import LANGUAGES
from pap.util.response import ApiError, bad_field, unavailable

BLOCKED = "This account can no longer send ratings or messages."


def alias() -> str:
    """The reader_intake login's database alias; 503 when the feature is off or not set up."""
    if not settings.READER_ENABLED:
        raise unavailable("Ratings and messages are not open yet.")
    name = str(settings.READER_DATABASE)
    if name not in settings.DATABASES or not settings.READER_KEY:
        raise unavailable("Ratings and messages are not set up on this server.")
    return name


def has_login() -> bool:
    """Whether this server has the reader_intake login, with the feature on or off."""
    return settings.READER_DATABASE in settings.DATABASES


def lock(db: str, key: str) -> None:
    """One at a time for `key`, until the transaction ends."""
    with connections[db].cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))


# ---------------------------------------------------------------- who is signed in


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def reader_of(token: str | None) -> Reader | None:
    """The reader of a live session, or None."""
    if not token or len(token) > 200:
        return None
    session = (
        ReaderSession.objects.using(alias())
        .select_related("reader")
        .filter(token_hash=_token_hash(token), expires_at__gt=timezone.now())
        .first()
    )
    if session is None or session.reader.erased_at is not None:
        return None
    return session.reader


def sign_out(token: str | None) -> None:
    if token:
        ReaderSession.objects.using(alias()).filter(token_hash=_token_hash(token)).delete()


def missing(reader: Reader, state: dict[str, bool]) -> list[str]:
    """Contacts that are switched on and this reader has not proved yet."""
    proved = {"email": reader.email_hmac, "phone": reader.phone_hmac}
    return [channel for channel in switches.channels_on(state) if not proved[channel]]


def describe(reader: Reader) -> dict[str, Any]:
    state = switches.states(alias())
    return {
        "signed_in": True,
        "email": contacts.mask(contacts.decrypt(reader.email_enc)),
        "verified": {"email": bool(reader.email_hmac), "phone": bool(reader.phone_hmac)},
        "missing": missing(reader, state),
        "blocked": reader.blocked_at is not None,
        "lang": reader.lang,
    }


def may_send(reader: Reader, feature: str) -> None:
    """Refuse a write unless its switch is on and every switched-on contact is proved."""
    state = switches.states(alias())
    if not switches.channels_on(state):
        raise ApiError(409, "sending_closed", "Sending is closed for now. Please try later.")
    if not state[feature]:
        raise ApiError(409, "feature_off", "This is switched off for now. Please try later.")
    if reader.blocked_at is not None:
        raise ApiError(403, "blocked", BLOCKED)
    if lacking := missing(reader, state):
        raise ApiError(
            403,
            "verification_needed",
            f"Verify your {' and '.join(lacking)} first.",
            {"missing": lacking},
        )


# ---------------------------------------------------------------- asking for a code


def _wait(seconds: float) -> ApiError:
    return ApiError(
        429,
        "too_many_requests",
        "Please wait before asking for another code.",
        {"retry_after_seconds": max(1, int(seconds))},
    )


def _check_limits(db: str, channel: str, contact_hash: str, now: datetime) -> None:
    sent = ReaderChallenge.objects.using(db)
    times = list(
        sent.filter(contact_hmac=contact_hash, created_at__gt=now - timedelta(days=1))
        .order_by("-created_at")
        .values_list("created_at", flat=True)[:CODES_PER_DAY]
    )
    if times and (age := (now - times[0]).total_seconds()) < RESEND_SECONDS:
        raise _wait(RESEND_SECONDS - age)
    if len(times) >= CODES_PER_HOUR:
        age = (now - times[CODES_PER_HOUR - 1]).total_seconds()
        if age < 3600:
            raise _wait(3600 - age)
    if len(times) >= CODES_PER_DAY:
        raise _wait(86400 - (now - times[-1]).total_seconds())
    cap = settings.READER_DAILY_EMAILS if channel == CHANNEL_EMAIL else settings.READER_DAILY_SMS
    today = sent.filter(channel_code=channel, created_at__gt=now - timedelta(days=1)).count()
    if today >= cap:
        raise ApiError(
            503, "daily_limit", "We cannot send more codes today. Please try again tomorrow."
        )


def _code_hash(challenge_id: UUID, code: str) -> str:
    return contacts.keyed_hash("code", f"{challenge_id}:{code}")


def request_code(
    *, channel: Any, contact: Any, lang: Any, consent: Any, reader: Reader | None
) -> dict[str, Any]:
    """Send a one-time code. A signed-in reader adds a missing contact; anyone else signs in."""
    db = alias()
    if channel not in CHANNELS:
        raise bad_field("channel", f"channel must be one of {', '.join(CHANNELS)}")
    if lang not in LANGUAGES:
        raise bad_field("lang", "lang must be en or ml")
    if channel not in switches.channels_on(switches.states(db)):
        raise ApiError(409, "channel_off", f"Verification by {channel} is switched off for now.")
    address = contacts.clean(channel, contact)
    if reader is not None:
        if reader.blocked_at is not None:
            raise ApiError(403, "blocked", BLOCKED)
        if getattr(reader, f"{channel}_hmac"):
            raise ApiError(409, "already_verified", f"Your {channel} is verified already.")
    elif consent is not True:
        raise ApiError(
            400,
            "consent_needed",
            "Please confirm that you are 18 or over and accept the privacy note.",
        )
    contact_hash = contacts.contact_hash(channel, address)
    code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
    now = timezone.now()
    with transaction.atomic(using=db):
        lock(db, f"reader-codes:{channel}")  # the daily cap holds even for requests at once
        ReaderChallenge.objects.using(db).filter(
            created_at__lt=now - timedelta(days=CHALLENGE_KEEP_DAYS)
        ).delete()
        _check_limits(db, channel, contact_hash, now)
        # Only the newest code works.
        ReaderChallenge.objects.using(db).filter(
            contact_hmac=contact_hash, closed_at__isnull=True
        ).update(closed_at=now)
        with connections[db].cursor() as cur:
            cur.execute("SELECT pap_uuidv7()")
            challenge_id = UUID(str(cur.fetchone()[0]))
        challenge = ReaderChallenge(
            id=challenge_id,
            channel_code=channel,
            contact_hmac=contact_hash,
            email_enc=contacts.encrypt(address) if channel == CHANNEL_EMAIL else None,
            reader_id=reader.id if reader else None,
            lang=lang,
            consent_version=CONSENT_VERSION,
            code_hash=_code_hash(challenge_id, code),
            expires_at=now + timedelta(minutes=CODE_MINUTES),
        )
        challenge.save(using=db, force_insert=True)
    try:
        messages.send_code(channel, address, code, lang)
    except messages.NotSent:
        # The person may try again at once: a code that never left does not count.
        ReaderChallenge.objects.using(db).filter(id=challenge_id).delete()
        raise ApiError(
            503, "not_sent", "We could not send the code. Please try again in a few minutes."
        ) from None
    return {
        "challenge_id": str(challenge_id),
        "channel": channel,
        "expires_in_seconds": CODE_MINUTES * 60,
        "resend_after_seconds": RESEND_SECONDS,
    }


# ---------------------------------------------------------------- proving a code


@dataclass(frozen=True)
class SignIn:
    reader: Reader
    token: str | None  # None: the reader was signed in already and added a contact
    expires_at: datetime | None


_EXPIRED = ApiError(400, "code_expired", "This code no longer works. Ask for a new one.")


def _expired() -> ApiError:
    return ApiError(_EXPIRED.status, _EXPIRED.code, _EXPIRED.message)


def confirm_code(*, challenge_id: Any, code: Any, reader: Reader | None) -> SignIn:
    db = alias()
    try:
        wanted = UUID(str(challenge_id))
    except ValueError as exc:
        raise _expired() from exc
    given = "".join(code.split()) if isinstance(code, str) else ""
    # Failures are raised after the block: a wrong try must be counted, not rolled back.
    failure: ApiError | None = None
    result: SignIn | None = None
    with transaction.atomic(using=db):
        challenge = ReaderChallenge.objects.using(db).select_for_update().filter(id=wanted).first()
        now = timezone.now()
        if (
            challenge is None
            or challenge.closed_at is not None
            or challenge.expires_at <= now
            or challenge.attempts >= CODE_TRIES
            # A code asked for while signed in works only for that reader.
            or challenge.reader_id not in (None, reader.id if reader else None)
        ):
            failure = _expired()
        elif challenge.channel_code not in switches.channels_on(switches.states(db)):
            failure = ApiError(409, "channel_off", "This verification is switched off for now.")
        else:
            challenge.attempts += 1
            if hmac.compare_digest(challenge.code_hash, _code_hash(challenge.id, given)):
                challenge.closed_at = now
                challenge.save(using=db, update_fields=["attempts", "closed_at"])
                result, failure = _accept(db, challenge, now)
            else:
                challenge.save(using=db, update_fields=["attempts"])
                left = CODE_TRIES - challenge.attempts
                failure = (
                    ApiError(400, "code_wrong", "That code is not right.", {"tries_left": left})
                    if left
                    else _expired()
                )
    if failure is not None:
        raise failure
    assert result is not None  # noqa: S101 - one of the two is always set
    return result


def _accept(
    db: str, challenge: ReaderChallenge, now: datetime
) -> tuple[SignIn | None, ApiError | None]:
    """The contact is proved: add it to the signed-in reader, or sign its owner in."""
    column = f"{challenge.channel_code}_hmac"
    lock(db, f"reader-contact:{challenge.contact_hmac}")
    readers = Reader.objects.using(db).select_for_update()
    owner = readers.filter(**{column: challenge.contact_hmac}).first()
    if challenge.reader_id is not None:
        mine = readers.get(id=challenge.reader_id)
        if owner is not None and owner.id != mine.id:
            return None, ApiError(
                409,
                "contact_in_use",
                f"This {challenge.channel_code} belongs to another account. Sign in with it and "
                "delete that account first.",
            )
        setattr(mine, column, challenge.contact_hmac)
        if challenge.email_enc:
            mine.email_enc = challenge.email_enc
        mine.last_used_at = now
        mine.save(using=db, update_fields=[column, "email_enc", "last_used_at"])
        return SignIn(mine, None, None), None
    if owner is not None and owner.blocked_at is not None:
        return None, ApiError(403, "blocked", BLOCKED)
    if owner is None:
        owner = Reader(**{column: challenge.contact_hmac})
    if challenge.email_enc:
        owner.email_enc = challenge.email_enc
    owner.lang = challenge.lang
    owner.consent_version = challenge.consent_version or CONSENT_VERSION
    owner.consented_at = owner.last_used_at = now
    owner.save(using=db)
    ReaderSession.objects.using(db).filter(reader_id=owner.id, expires_at__lte=now).delete()
    token = secrets.token_urlsafe(32)
    expires = now + timedelta(days=SESSION_DAYS)
    ReaderSession.objects.using(db).create(
        reader_id=owner.id, token_hash=_token_hash(token), expires_at=expires
    )
    return SignIn(owner, token, expires), None


def used(db: str, reader: Reader) -> None:
    Reader.objects.using(db).filter(id=reader.id).update(last_used_at=timezone.now())


# ---------------------------------------------------------------- deleting one's details


def erase(db: str, reader_id: UUID) -> None:
    """Remove the contact details, sessions, codes and ratings. Messages stay without a name:
    staff may have acted on them. A blocked reader's hashes stay, so the block holds."""
    with transaction.atomic(using=db):
        reader = Reader.objects.using(db).select_for_update().get(id=reader_id)
        ReaderSession.objects.using(db).filter(reader_id=reader.id).delete()
        hashes = [h for h in (reader.email_hmac, reader.phone_hmac) if h]
        ReaderChallenge.objects.using(db).filter(reader_id=reader.id).delete()
        # Codes to these addresses still count against the limits, but hold no address.
        ReaderChallenge.objects.using(db).filter(contact_hmac__in=hashes).update(
            email_enc=None, closed_at=timezone.now()
        )
        WorkRating.objects.using(db).filter(reader_id=reader.id).delete()
        reader.email_enc = None
        if reader.blocked_at is None:
            reader.email_hmac = reader.phone_hmac = None
        reader.erased_at = timezone.now()
        reader.save(using=db, update_fields=["email_enc", "email_hmac", "phone_hmac", "erased_at"])


def clean_up() -> dict[str, int]:
    """Daily: old codes, ended sessions, and accounts nobody used for a year.
    Also when the feature is off: details already given are still deleted on time."""
    off_with_login = has_login() and not settings.READER_ENABLED
    db = str(settings.READER_DATABASE) if off_with_login else alias()
    now = timezone.now()
    codes = (
        ReaderChallenge.objects.using(db)
        .filter(created_at__lt=now - timedelta(days=CHALLENGE_KEEP_DAYS))
        .delete()[0]
    )
    sessions = ReaderSession.objects.using(db).filter(expires_at__lte=now).delete()[0]
    unused = list(
        Reader.objects.using(db)
        .filter(erased_at__isnull=True, last_used_at__lt=now - timedelta(days=UNUSED_DAYS))
        .values_list("id", flat=True)
    )
    for reader_id in unused:
        erase(db, reader_id)
    return {"codes": codes, "sessions": sessions, "accounts": len(unused)}
