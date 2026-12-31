"""Constants of search."""

from pap.shared.constants import PLACE_ASSEMBLY, PLACE_DISTRICT, PLACE_LOCAL_BODY, PLACE_LOK_SABHA

MIN_LENGTH = 2
# Places that come before wards when their name begins with the typed text.
BIGGER_PLACES = (PLACE_LOK_SABHA, PLACE_ASSEMBLY, PLACE_LOCAL_BODY, PLACE_DISTRICT)
MIN_SIMILARITY = 0.3
WORD_END = "([^[:alnum:]]|$)"  # not \m or \y, see matches_of_kind
# Folded-name match: how much of the typed key must be found inside the stored key.
MIN_KEY_SIMILARITY = 0.6
