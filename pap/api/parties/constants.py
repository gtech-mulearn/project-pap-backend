"""Constants of the parties API."""

from pap.api.common.constants import LEVEL_LOCAL_BODY_HEAD, LEVEL_MLA, LEVEL_MP

# Levels whose seats count towards a party's representation.
PARTY_HOLDER_LEVELS = (LEVEL_MP, LEVEL_MLA, LEVEL_LOCAL_BODY_HEAD)
