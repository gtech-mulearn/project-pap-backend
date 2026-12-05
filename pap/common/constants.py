"""Constants of the common app (health checks and the heartbeat)."""

HEARTBEAT_KEY = "pap:heartbeat:beat"
HEARTBEAT_TTL_SECONDS = 600
# beat schedules the heartbeat every 30 s; allow a few misses before calling it unhealthy.
MAX_HEARTBEAT_AGE_SECONDS = 120
