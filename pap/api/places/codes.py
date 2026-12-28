"""Official codes of places: the Local Government Directory (LGD) and the Election Commission."""

from __future__ import annotations

from django.db.models import Q

from pap.shared.constants import PLACE_DISTRICT
from pap.util.response import bad_request

MAX_CODE = 9  # digits


def _digits(name: str, value: str) -> str:
    if not (value.isascii() and value.isdigit() and len(value) <= MAX_CODE):
        raise bad_request(f"{name} must be a number, for example 77", {"field": name})
    return value


def has_lgd_code(value: str) -> Q:
    """A local body or a district with this LGD code. A district's code is in its ID only."""
    code = _digits("lgd_code", value)
    return Q(lgd_code=code) | Q(
        place_type_code=PLACE_DISTRICT, public_id__endswith=f"/district:{code}"
    )


def eci_number(value: str) -> int:
    """A seat's number in the delimitation order. Assembly and Lok Sabha seats count apart."""
    return int(_digits("eci_number", value))
