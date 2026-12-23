"""What the public map shows, as the admins set it (map_setting, alter 0026).

Admins change these in the console (PATCH /staff/v1/settings/map, pap/staff/maps.py). A setting
nobody has changed has its value in DEFAULTS. Three things are fixed here on purpose:

- the addresses of the street backgrounds: an admin picks from BACKGROUNDS, so a stolen account
  cannot send readers to another site;
- the credit of a background; the credit of a shape comes from its source record;
- the colours: the website uses one neutral colour for every area, never a party's (rule 9).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django.conf import settings

from pap.db.models import MapSetting

ENABLED = "enabled"
LEVELS = "levels"
BACKGROUND = "background"
USE_LOCATION = "use_location"
PIN_SEARCH = "pin_search"
START_PLACE = "start_place"
NOTICE = "notice"

LEVEL_AC = "ac"
LEVEL_LOCAL_BODY = "local_body"
LEVEL_WARD = "ward"
MAP_LEVELS = (LEVEL_AC, LEVEL_LOCAL_BODY, LEVEL_WARD)

DEFAULTS: dict[str, Any] = {
    ENABLED: False,
    LEVELS: list(MAP_LEVELS),
    BACKGROUND: "none",
    USE_LOCATION: True,
    PIN_SEARCH: False,
    START_PLACE: None,  # none: the map opens on every shape the state has
    NOTICE: {
        "en": "Provisional boundary. The line on the map may not be exact.",
        "ml": "താൽക്കാലിക അതിർത്തി. മാപ്പിലെ രേഖ കൃത്യമായിരിക്കണമെന്നില്ല.",
    },
}

# Licences that let us hand a shape on in the open downloads. Every other one (also
# "unknown") is shown with its credit and link only.
OPEN_LICENCES = frozenset({"cc0", "cc_by_4", "cc_by_sa_4", "godl_india", "public_domain"})


@dataclass(frozen=True)
class Background:
    code: str
    label: str
    type: str | None  # raster (tile images), pmtiles (one file), or none
    url: str
    credit: str
    credit_url: str
    max_zoom: int


def backgrounds() -> dict[str, Background]:
    osm = ("© OpenStreetMap contributors", "https://www.openstreetmap.org/copyright")
    return {
        b.code: b
        for b in (
            Background("none", "No background", None, "", "", "", 0),
            Background("own_streets", "Our own street map", "pmtiles", settings.MAP_TILES_URL,
                       *osm, 15),
            Background("osm", "OpenStreetMap", "raster",
                       "https://tile.openstreetmap.org/{z}/{x}/{y}.png", *osm, 19),
        )
    }  # fmt: skip


def is_set_up(background: Background) -> bool:
    return background.type is None or bool(background.url)


def values(state: str, alias: str = "default") -> dict[str, Any]:
    """Every setting of a state and its value now."""
    latest = (
        MapSetting.objects.using(alias)
        .filter(state_code=state)
        .order_by("code", "-id")
        .distinct("code")
        .values_list("code", "value")
    )
    return {**DEFAULTS, **dict(latest)}


def latest_change(state: str, alias: str = "default") -> str:
    """The ID of the last change to a state's settings ("" when none)."""
    found = (
        MapSetting.objects.using(alias)
        .filter(state_code=state)
        .order_by("-id")
        .values_list("id", flat=True)
        .first()
    )
    return str(found or "")
