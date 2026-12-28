"""Constants of the common app (health checks and the heartbeat)."""

HEARTBEAT_KEY = "pap:heartbeat:beat"
HEARTBEAT_TTL_SECONDS = 600
# beat schedules the heartbeat every 30 s; allow a few misses before calling it unhealthy.
MAX_HEARTBEAT_AGE_SECONDS = 120

# The daily clean-up of readers' details (`manage.py clean_readers --daily`).
CLEANER_EVERY_SECONDS = 24 * 60 * 60
CLEANER_RETRY_SECONDS = 60 * 60
# A day, plus time for a failed run to be tried again.
MAX_CLEANER_AGE_SECONDS = 26 * 60 * 60
