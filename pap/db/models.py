"""Django discovers models from this module; the tables are grouped by topic."""

from .base import CurrentProjection, Entity, Identity
from .declarations import (
    Affidavit,
    AffidavitAsset,
    AffidavitCase,
    AffidavitCurrent,
    AffidavitEducation,
    AffidavitLiability,
)
from .elections import Candidacy, Contest, ElectionCurrent
from .maps import Boundary, MapSetting, PinCodeWard
from .observations import (
    CoverageEntry,
    FieldObservation,
    FieldObservationSource,
    Front,
    FrontMembership,
    GovernmentClaim,
    LocalBodyDistrict,
    PersonLink,
)
from .people import (
    LegislatureTerm,
    OfficeTermCurrent,
    OrganisationCurrent,
    PartyCurrent,
    PersonCurrent,
    PersonRedirect,
    Post,
)
from .places import PlaceCurrent, PlaceOverlap
from .promises import EvidenceLink, Manifesto, Promise, PromiseCurrent, PromisePlace, Topic
from .readers import (
    FeatureSwitch,
    Reader,
    ReaderChallenge,
    ReaderSession,
    ReportReply,
    WorkRating,
)
from .reports import Report, ServiceAccount
from .sources import Claim, ClaimEvent, SourceCurrent, SourceRecord
from .works import (
    FundPositionCurrent,
    FundSchemeCurrent,
    LoanCurrent,
    MoneyEvent,
    WorkCurrent,
    WorkPlace,
)

__all__ = [
    "Affidavit",
    "AffidavitAsset",
    "AffidavitCase",
    "AffidavitCurrent",
    "AffidavitEducation",
    "AffidavitLiability",
    "Boundary",
    "Candidacy",
    "Claim",
    "ClaimEvent",
    "Contest",
    "CoverageEntry",
    "CurrentProjection",
    "ElectionCurrent",
    "Entity",
    "EvidenceLink",
    "FeatureSwitch",
    "FieldObservation",
    "FieldObservationSource",
    "Front",
    "FrontMembership",
    "FundPositionCurrent",
    "FundSchemeCurrent",
    "GovernmentClaim",
    "Identity",
    "LegislatureTerm",
    "LoanCurrent",
    "LocalBodyDistrict",
    "Manifesto",
    "MapSetting",
    "MoneyEvent",
    "OfficeTermCurrent",
    "OrganisationCurrent",
    "PartyCurrent",
    "PersonCurrent",
    "PersonLink",
    "PersonRedirect",
    "PinCodeWard",
    "PlaceCurrent",
    "PlaceOverlap",
    "Post",
    "Promise",
    "PromiseCurrent",
    "PromisePlace",
    "Reader",
    "ReaderChallenge",
    "ReaderSession",
    "Report",
    "ReportReply",
    "ServiceAccount",
    "SourceCurrent",
    "SourceRecord",
    "Topic",
    "WorkCurrent",
    "WorkPlace",
    "WorkRating",
]
