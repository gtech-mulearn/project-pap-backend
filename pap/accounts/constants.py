"""Sign-in constants (pap/accounts/ only)."""

# ---------------------------------------------------------------- passwords and locks
# Wrong passwords or 2FA codes in a row before the account is locked, and for how long.
MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 15
# Longer passwords are refused before hashing (Argon2 cost grows with length).
MAX_PASSWORD_LENGTH = 256

# ---------------------------------------------------------------- 2FA
# The password step hands back a signed note that is good for the 2FA step only.
MFA_STEP_SALT = "pap.accounts.mfa-step"
MFA_STEP_SECONDS = 5 * 60
TOTP_ISSUER = "PAP staff"
TOTP_INTERVAL = 30  # seconds per code
TOTP_WINDOW = 1  # steps accepted either side of now (clock drift)
RECOVERY_CODE_COUNT = 10
RECOVERY_CODE_LENGTH = 10  # base32 letters (50 bits), shown as xxxxx-xxxxx

# ---------------------------------------------------------------- tokens
REFRESH_COOKIE = "pap_refresh"
REFRESH_COOKIE_PATH = "/staff/v1/auth/"
MIN_SIGNING_KEY_LENGTH = 32

# ---------------------------------------------------------------- what a session still owes
# A signed-in person with one of these may only see themselves, change their password, set
# up 2FA and sign out until it is done.
PENDING_PASSWORD = "password_change_required"  # noqa: S105 - a code, not a secret
PENDING_MFA_ENROL = "mfa_enrolment_required"
PENDING_MFA_SIGN_IN = "mfa_sign_in_required"
PENDING_MESSAGES = {
    PENDING_PASSWORD: "Choose your own password first (POST /staff/v1/auth/me/password).",
    PENDING_MFA_ENROL: (
        "Your role needs two-step sign-in: set up an authenticator app first "
        "(POST /staff/v1/auth/me/mfa/enrol, then .../confirm)."
    ),
    PENDING_MFA_SIGN_IN: (
        "Your role now needs two-step sign-in: sign out and sign in again with your "
        "authenticator code."
    ),
}

# ---------------------------------------------------------------- session ends (user_session)
REVOKE_SIGNED_OUT = "signed_out"
REVOKE_EVERYWHERE = "signed_out_everywhere"
REVOKE_REUSED = "refresh_reused"
REVOKE_PASSWORD = "password_changed"  # noqa: S105 - a code, not a secret
REVOKE_PASSWORD_RESET = "password_reset_by_admin"  # noqa: S105 - a code
REVOKE_MFA_RESET = "mfa_reset_by_admin"
REVOKE_DEACTIVATED = "deactivated"

# ---------------------------------------------------------------- answers
SIGN_IN_FAILED = (
    "Sign-in failed. Check your name and password. After "
    f"{MAX_FAILED_ATTEMPTS} failed tries in a row the account is locked for {LOCK_MINUTES} "
    "minutes."
)
MFA_FAILED = (
    "That code was not accepted. Use the current code from your authenticator app, or one "
    "of your recovery codes."
)
