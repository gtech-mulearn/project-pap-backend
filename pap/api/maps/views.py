"""The public map.

GET /map/config                      what the map shows now, where it opens, its version
GET /map/shapes?level=&within=       shapes of one level inside a place, as GeoJSON
GET /map/shapes?level=self&within=   the shape of one place
GET /map/pins/{pin}                  the wards a PIN code reaches

`?state=` names the state (default: Kerala). A switched-off map, level or PIN search answers
404 here too, not only on the website. PIN search has its own
switch and needs no map. The reader's location is never asked for: the website
finds the area in the shapes it has.
"""

from __future__ import annotations

import re
from typing import Any

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.api.common.mixins import ApiViewMixin, NoHistoryMixin
from pap.api.maps import config, helpers
from pap.api.places.helpers import get_place
from pap.db.models import PlaceCurrent
from pap.shared.constants import PLACE_LOCAL_BODY
from pap.util.response import ApiError, bad_request

DEFAULT_STATE = "kl"
SELF = "self"
_STATE = re.compile(r"[a-z]{2}")
_PIN = re.compile(r"[1-9][0-9]{5}")
# Shapes asked for by the version they belong to; a change gives a new version, so a new
# address. An hour (not longer) also bounds how long a corrected name takes to appear.
VERSIONED_CACHE = "public, max-age=3600, stale-while-revalidate=300"


NO_WARDS = {
    "en": "No ward is recorded for this PIN code yet. Search for your local body by name.",
    "ml": "ഈ പിൻകോഡിന് ഇതുവരെ ഒരു വാർഡും രേഖപ്പെടുത്തിയിട്ടില്ല. നിങ്ങളുടെ തദ്ദേശ സ്ഥാപനത്തിന്റെ പേര് തിരയുക.",
}


def _off(code: str, message: str) -> ApiError:
    return ApiError(404, code, message)


class _MapView(NoHistoryMixin, ApiViewMixin, APIView):
    query_names = frozenset({"state"})

    def chosen(self, request: Request) -> tuple[str, dict[str, Any]]:
        state = request.query_params.get("state", DEFAULT_STATE)
        if not _STATE.fullmatch(state):
            raise bad_request("state is a two-letter state code, such as kl")
        return state, config.values(state)

    def open(self, request: Request) -> tuple[str, dict[str, Any]]:
        state, now = self.chosen(request)
        if not now[config.ENABLED]:
            raise _off("map_off", "The map is not open.")
        return state, now


class MapConfigView(_MapView):
    def get(self, request: Request) -> Response:
        state, now = self.chosen(request)
        shown = helpers.with_shape(state)
        area = helpers.bounds(shown.values("boundary_id")) if now[config.ENABLED] else None
        if area is None:  # off, or every shape has gone since it was turned on
            return Response(
                {"enabled": False, "state": state, "pin_search": now[config.PIN_SEARCH]}
            )
        background = config.backgrounds().get(now[config.BACKGROUND])
        start = shown.filter(public_id=now[config.START_PLACE] or "").first()
        return Response(
            {
                "enabled": True,
                "state": state,
                "map_version": helpers.map_version(state),
                "levels": now[config.LEVELS],
                "background": {
                    "code": background.code,
                    "type": background.type,
                    "url": background.url,
                    "credit": background.credit,
                    "credit_url": background.credit_url,
                    "max_zoom": background.max_zoom,
                }
                if background and background.type and config.is_set_up(background)
                else None,
                "use_location": now[config.USE_LOCATION],
                "pin_search": now[config.PIN_SEARCH],
                "notice": now[config.NOTICE],
                "bounds": area,
                "start": {
                    "id": start.public_id,
                    "type": start.place_type_code,
                    "name": start.name,
                    "bounds": helpers.bounds([start.boundary_id]),
                }
                if start
                else None,
            }
        )


class MapShapesView(_MapView):
    query_names = frozenset({"state", "level", "within", "v"})
    current = False

    def get(self, request: Request) -> Response:
        state, now = self.open(request)
        level = request.query_params.get("level", "")
        ref = request.query_params.get("within")
        if level not in (*config.MAP_LEVELS, SELF):
            raise bad_request(f"level is one of: {', '.join((*config.MAP_LEVELS, SELF))}")
        within = get_place(ref) if ref else None
        if within is not None and within.state_code != state:
            raise bad_request("`within` is a place of another state; send its `state` too")
        if level == SELF:
            if within is None:
                raise bad_request("level=self needs `within`, the place to show")
            places = [within]
            needed = helpers.level_of(within)
        else:
            self._small_enough(level, within)
            needed = level
        if needed is not None and needed not in now[config.LEVELS]:
            raise _off("level_off", "This level of the map is not open.")
        if level != SELF:
            places = helpers.places_in(within, state, level)
        version = helpers.map_version(state)
        self.current = request.query_params.get("v") == version
        return Response({"map_version": version, **helpers.collection(places, self.facts)})

    @staticmethod
    def _small_enough(level: str, within: PlaceCurrent | None) -> None:
        """Seats may be asked for a whole state, local bodies need a place around them, and
        wards need their Assembly seat or local body: more would be too much for a phone."""
        if level == config.LEVEL_LOCAL_BODY and within is None:
            raise bad_request("local bodies need `within`: a seat or a district")
        if level == config.LEVEL_WARD and (
            within is None
            or (within.seat_type_code != "ac" and within.place_type_code != PLACE_LOCAL_BODY)
        ):
            raise bad_request("wards need `within`: an Assembly seat or a local body")

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        if self.current and response.status_code in (200, 304):
            response["Cache-Control"] = VERSIONED_CACHE
        return response


class MapPinView(_MapView):
    def get(self, request: Request, pin: str) -> Response:
        # Its own switch: PIN search may open before the map (owner decision, 27 Dec 2026).
        state, now = self.chosen(request)
        if not now[config.PIN_SEARCH]:
            raise _off("pin_search_off", "PIN code search is not open.")
        if not _PIN.fullmatch(pin):
            raise bad_request("a PIN code is 6 digits and does not start with 0")
        wards = helpers.wards_of_pin(pin, state)
        return Response({"pin": pin, "wards": wards, "message": None if wards else NO_WARDS})
