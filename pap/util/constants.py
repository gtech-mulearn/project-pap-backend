"""Constants of the response envelope."""

CACHE_CONTROL = "public, max-age=60, stale-while-revalidate=300"
# For the average score of a work, which readers expect to see move soon after a rating.
CACHE_CONTROL_SHORT = "public, max-age=10"
NO_STORE = "no-store"
