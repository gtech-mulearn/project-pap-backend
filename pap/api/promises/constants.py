"""Constants of the promises API."""

from pap.api.common.constants import STATUS_COMPLETED, STATUS_IN_PROGRESS, STATUS_MODIFIED

# Statuses that count as "moving": the promise has an official record of progress.
MOVING = (STATUS_IN_PROGRESS, STATUS_COMPLETED, STATUS_MODIFIED)
