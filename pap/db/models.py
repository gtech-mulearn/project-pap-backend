"""Django discovers models from this module; the tables are grouped by topic."""

from .base import CurrentProjection, Entity, Identity
from .elections import Candidacy, Contest, ElectionCurrent
from .people import (
    LegislatureTerm,
    OfficeTermCurrent,
    OrganisationCurrent,
    PartyCurrent,
    PersonCurrent,
    Post,
)
from .places import PlaceCurrent, PlaceOverlap
from .promises import EvidenceLink, Manifesto, Promise, PromiseCurrent, PromisePlace, Topic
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
    "Candidacy",
    "Claim",
    "ClaimEvent",
    "Contest",
    "CurrentProjection",
    "ElectionCurrent",
    "Entity",
    "EvidenceLink",
    "FundPositionCurrent",
    "FundSchemeCurrent",
    "Identity",
    "LegislatureTerm",
    "LoanCurrent",
    "Manifesto",
    "MoneyEvent",
    "OfficeTermCurrent",
    "OrganisationCurrent",
    "PartyCurrent",
    "PersonCurrent",
    "PlaceCurrent",
    "PlaceOverlap",
    "Post",
    "Promise",
    "PromiseCurrent",
    "PromisePlace",
    "Report",
    "ServiceAccount",
    "SourceCurrent",
    "SourceRecord",
    "Topic",
    "WorkCurrent",
    "WorkPlace",
]
