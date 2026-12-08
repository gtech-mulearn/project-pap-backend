"""Constants of the works rules (status and money totals)."""

from decimal import Decimal

# No money event for this many months past the due date means the work is stalled.
STALL_MONTHS = 12
SANCTION_EVENTS = ("administrative_sanction", "technical_sanction", "revised_order")
RELEASE_EVENTS = ("release",)
SPEND_EVENTS = ("running_bill", "final_bill", "other_payment")
COMPLETION_EVENTS = ("completion_certificate", "utilisation_certificate")
# One tenth: money shares are shown to one decimal.
TENTH = Decimal("0.1")
