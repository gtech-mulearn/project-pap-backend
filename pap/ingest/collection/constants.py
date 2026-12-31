"""Constants of the collection template loader."""

from pathlib import Path

from pap.ingest import birth_date
from pap.ingest.constants import REFERENCE_DIR

TEMPLATE_ID = "pap.collection"
# Major version the loader understands; minor versions only add help text or list entries.
TEMPLATE_MAJOR = "2"
SPEC_PATH: Path = REFERENCE_DIR / "collection_v2.json"

# Layout of every data tab: row 1 column names, row 2 machine keys, row 3 help, data from 4.
ROW_LABELS = 1
ROW_KEYS = 2
FIRST_DATA_ROW = 4
# Tabs of the template that hold no data rows.
GUIDE_TABS = ("Start here", "Column guide", "Lists")
# Defined names on Start here.
NAME_STATE = "SelectedState"
NAME_LANGUAGE = "LocalLanguage"

# Pick lists filled per state from the database. Their cells are resolved against the
# database and the workbook (resolve.py), never against the copy in the uploaded file.
DATA_LISTS = frozenset(
    {
        "party",
        "alliance",
        "ac",
        "pc",
        "seat_all",
        "place_all",
        "local_body",
        "district",
        "election",
        "fund_scheme",
    }
)

# Verification in the sheet (template 2.1, 16 Dec 2026): a checker ticks "Verified?" after
# checking the row against its source, with the email they sign in with in "Verified by";
# the sheet's script stamps "Verified at". On upload the row's claims get a 'verified' event
# in that checker's name (importer.py). Optional: files without these columns load as before.
VERIFY_TICK = "is_verified"
VERIFY_BY = "verified_by"
VERIFY_AT = "verified_at"
VERIFY_COLUMNS = (VERIFY_TICK, VERIFY_BY, VERIFY_AT)
# A local-language name is often printed in another document than the rest of its row (a party's
# Malayalam name in the Kerala Gazette, its English name in an ECI list). These two columns cite
# that document; left empty, the name is credited to the row's own source.
LOCAL_NAME = "name_local"
LOCAL_SOURCE = "local_source_ref"
LOCAL_PAGE = "local_page"
# A member's date of birth is often printed on their official profile, not in the affidavit the
# row is about. This column cites that page; left empty, the date is credited to the affidavit.
BIRTH_SOURCE = "birth_date_source_ref"
# Columns that cite one value of the row, and that value's column. A source that cannot be used
# leaves out only that value: it is never credited to the row's own source instead (rule 1).
OWN_SOURCES = {LOCAL_SOURCE: LOCAL_NAME, BIRTH_SOURCE: birth_date.FIELD}
OWN_SOURCE_NAMES = {LOCAL_SOURCE: "local-language name", BIRTH_SOURCE: "date of birth"}
LOCAL_SOURCE_TABS = ("Parties", "Alliances", "Local bodies", "Elections")
# Columns added after files were already in use (issue #109; the local name's own source and
# "names no place" on 30 Dec 2026; a member's date of birth on 31 Dec 2026). A file without them is
# complete.
LATER_COLUMNS = frozenset(
    {
        ("Works", "recommended_on"),
        ("Works", "work_category"),
        ("Works", "place_not_stated"),
        ("Elections", LOCAL_NAME),
        ("Affidavits", birth_date.FIELD),
        ("Affidavits", BIRTH_SOURCE),
        *((tab, LOCAL_SOURCE) for tab in LOCAL_SOURCE_TABS),
        *((tab, LOCAL_PAGE) for tab in LOCAL_SOURCE_TABS),
    }
)
# A "Verified at" with no UTC offset is read as India time (the sheet's script writes +05:30).
SHEET_UTC_OFFSET_MINUTES = 330

# Tabs that hold private working data: loaded, never published (RTI tracking).
PRIVATE_TABS = frozenset({"RTI requests", "RTI replies", "Coverage"})
# Tabs read and checked but not written: the storage is not decided yet.
NOT_STORED_TABS = {"State debt": "the storage of state debt figures is not decided yet"}

# ISO 3166-2:IN subdivision codes, lowercase (URL and partition key).
STATE_CODES = {
    "Andhra Pradesh": "ap",
    "Arunachal Pradesh": "ar",
    "Assam": "as",
    "Bihar": "br",
    "Chhattisgarh": "ct",
    "Goa": "ga",
    "Gujarat": "gj",
    "Haryana": "hr",
    "Himachal Pradesh": "hp",
    "Jharkhand": "jh",
    "Karnataka": "ka",
    "Kerala": "kl",  # the name until 24 Aug 2026; sheets and older documents still use it
    "Keralam": "kl",  # Act 18 of 2026, from 25 Aug 2026
    "Madhya Pradesh": "mp",
    "Maharashtra": "mh",
    "Manipur": "mn",
    "Meghalaya": "ml",
    "Mizoram": "mz",
    "Nagaland": "nl",
    "Odisha": "or",
    "Punjab": "pb",
    "Rajasthan": "rj",
    "Sikkim": "sk",
    "Tamil Nadu": "tn",
    "Telangana": "tg",
    "Tripura": "tr",
    "Uttar Pradesh": "up",
    "Uttarakhand": "ut",
    "West Bengal": "wb",
    "Andaman and Nicobar Islands": "an",
    "Chandigarh": "ch",
    "Dadra and Nagar Haveli and Daman and Diu": "dh",
    "Delhi": "dl",
    "Jammu and Kashmir": "jk",
    "Ladakh": "la",
    "Lakshadweep": "ld",
    "Puducherry": "py",
}

# Unicode script of each local language (rule 8: a local-language cell is in its own script).
SCRIPT_RANGES = {
    "as": ("ঀ", "৿"),
    "bn": ("ঀ", "৿"),
    "brx": ("ऀ", "ॿ"),
    "doi": ("ऀ", "ॿ"),
    "gu": ("઀", "૿"),
    "hi": ("ऀ", "ॿ"),
    "kn": ("ಀ", "೿"),
    "kok": ("ऀ", "ॿ"),
    "mai": ("ऀ", "ॿ"),
    "ml": ("ഀ", "ൿ"),
    "mni": ("ꯀ", "꯿"),
    "mr": ("ऀ", "ॿ"),
    "ne": ("ऀ", "ॿ"),
    "or": ("଀", "୿"),
    "pa": ("਀", "੿"),
    "sa": ("ऀ", "ॿ"),
    "sat": ("᱐", "᱿"),
    "sd": ("؀", "ۿ"),
    "ta": ("஀", "௿"),
    "te": ("ఀ", "౿"),
    "ur": ("؀", "ۿ"),
    "ks": ("؀", "ۿ"),
}

# Template codes -> codes the API rules already use.
AMOUNT_BASIS = {
    "this_transaction": "transaction",
    "cumulative_so_far": "cumulative",
    "revised_total": "revised_total",
}
ELECTION_TYPES = {
    # template code: (stored election_type_code, ID kind prefix, seat type of its contests)
    "assembly_general": ("ac_general", "ac-general", "ac"),
    "assembly_bye": ("ac_bye", "ac-bye", "ac"),
    "lok_sabha_general": ("pc_general", "pc-general", "pc"),
    "lok_sabha_bye": ("pc_bye", "pc-bye", "pc"),
    "local_general": ("lb_general", "lb-general", "ward"),
    "local_bye": ("lb_bye", "lb-bye", "ward"),
}
# Posts held at a seat, at the state, at a ward, or at a local body.
SEAT_POSTS = {"mp": "pc", "mla": "ac"}
STATE_POSTS = frozenset({"chief_minister", "minister"})
WARD_POST_CODES = frozenset({"ward_member", "councillor"})
# How a term started, as stored on office terms (the API reads start_kind_code).
START_KINDS = {
    "general_election": "elected",
    "by_election": "by_election",
    "nominated": "nominated",
    "elected_by_council": "elected_by_council",
}
RTI_STATES = {
    "sent": "filed",
    "reply_received": "replied",
    "partial_reply": "replied",
    "refused": "closed",
    "no_reply": "filed",
    "appeal_filed": "filed",
    "closed": "closed",
}
# A request only moves forward through these, whatever an older sheet still says.
RTI_ORDER = ("prepared", "filed", "replied", "closed")
# Words dropped when comparing election names ("Kerala Assembly election 2026").
ELECTION_NOISE_WORDS = frozenset({"election", "elections", "general"})
