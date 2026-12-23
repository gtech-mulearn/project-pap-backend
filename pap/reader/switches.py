"""The on/off switches of the reader features.

Admins change them in the console (PATCH /staff/v1/settings/features). Each change is a new
row of feature_switch, so who switched what and when is never lost. The master switch is the
server setting PAP_READER_ENABLED: off means every reader address answers 503.
"""

from __future__ import annotations

from django.conf import settings

from pap.db.models import FeatureSwitch
from pap.reader.constants import CHANNEL_EMAIL, CHANNEL_PHONE

EMAIL = "email_verification"
PHONE = "phone_verification"
RATINGS = "ratings"
COMMENTS = "comments"
ERROR_REPORTS = "error_reports"
RIGHT_OF_REPLY = "right_of_reply"

# The state of a switch nobody has changed yet (owner decision, 23 Dec 2026: phone off).
DEFAULTS: dict[str, bool] = {
    EMAIL: True,
    PHONE: False,
    RATINGS: True,
    COMMENTS: True,
    ERROR_REPORTS: True,
    RIGHT_OF_REPLY: True,
}
CHANNEL_SWITCH = {CHANNEL_EMAIL: EMAIL, CHANNEL_PHONE: PHONE}


def states(alias: str = "default") -> dict[str, bool]:
    """Every switch and whether it is on now."""
    latest = (
        FeatureSwitch.objects.using(alias)
        .order_by("code", "-id")
        .distinct("code")
        .values_list("code", "is_on")
    )
    return {**DEFAULTS, **dict(latest)}


def channels_on(state: dict[str, bool]) -> list[str]:
    """The contacts a reader must prove: email, phone, both, or none (then nobody may send)."""
    return [channel for channel, code in CHANNEL_SWITCH.items() if state[code]]


def ratings_shown(alias: str = "default") -> bool:
    return bool(settings.READER_ENABLED) and states(alias)[RATINGS]
