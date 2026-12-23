"""Constants of the reader accounts, ratings and messages (pap/reader/ only)."""

CHANNEL_EMAIL = "email"
CHANNEL_PHONE = "phone"
CHANNELS = (CHANNEL_EMAIL, CHANNEL_PHONE)

# ---------------------------------------------------------------- one-time codes
CODE_DIGITS = 6
CODE_MINUTES = 10
CODE_TRIES = 5
RESEND_SECONDS = 60
CODES_PER_HOUR = 5  # to one email or phone
CODES_PER_DAY = 10
CHALLENGE_KEEP_DAYS = 2  # long enough for the daily limits above

# ---------------------------------------------------------------- sessions and accounts
COOKIE = "pap_reader"
COOKIE_PATH = "/api/v1/reader/"
SESSION_DAYS = 30
UNUSED_DAYS = 365  # an account not used for this long is erased
# Raise it when the privacy note changes in a way readers must accept again.
CONSENT_VERSION = "2026-12"

# ---------------------------------------------------------------- messages
MESSAGES_PER_HOUR = 10  # from one reader
MAX_LISTED = 100
INTAKE_SERVICE_KEY = "report_intake"
TYPE_ERROR = "error"
TYPE_COMMENT = "comment"
TYPE_RIGHT_OF_REPLY = "right_of_reply"
SENDER_ROLES = ("representative", "authorised_person", "party_office")
# What a message of each type may be about (entity types); None: anything, or nothing.
TARGETS: dict[str, tuple[str, ...] | None] = {
    TYPE_ERROR: None,
    TYPE_COMMENT: ("work",),
    TYPE_RIGHT_OF_REPLY: ("person", "party"),
}
