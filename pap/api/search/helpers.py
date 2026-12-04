"""Search over the names of every published record (full text is not built yet).

A record matches when its name, in any of the site's languages, contains the text
(case-insensitive) or is trigram-similar to it (pg_trgm, similarity above 0.3). The
score is the best similarity. Results come grouped by kind in a fixed order, then best
score first, then English name (never a ranking of people or parties: rule 9 is about
presentation, this only orders matches of the reader's own words).
"""

from __future__ import annotations

from typing import Any

from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import F, Q
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, Greatest

from pap.api.common.constants import SEARCH_KINDS
from pap.api.records.helpers import LABELLED
from pap.db.models import SourceRecord
from pap.util.response import bad_request

MIN_LENGTH = 2
MIN_SIMILARITY = 0.3
# Languages whose names are searched (the two required ones; others are not stored yet).
LANGUAGE_TAGS = ("en", "ml")
KIND_ORDER = ("place", "person", "promise", "work", "party", "election", "source")


def check_query(q: str, kind: str | None) -> str:
    """The trimmed search text, or a 400 for text that is too short or an unknown type."""
    if len(q.strip()) < MIN_LENGTH:
        raise bad_request(f"q needs at least {MIN_LENGTH} characters")
    if kind and kind not in SEARCH_KINDS:
        raise bad_request(f"type must be one of {', '.join(SEARCH_KINDS)}")
    return q.strip()


def _matches_of_kind(q: str, text: str, kind: str, limit: int) -> list[dict[str, Any]]:
    _, model, subtype, name_column = next(item for item in LABELLED if item[0] == kind)
    rows = model.objects.all()
    if kind == "source":
        # A source that is not publishable (restricted, link only) is never listed.
        rows = rows.filter(entity_id__in=SourceRecord.objects.filter(publishable=True).values("id"))
    label = Coalesce("short_name", "name") if kind == "party" else F(name_column)
    rows = rows.annotate(label=label)
    scores = []
    match = Q()
    for tag in LANGUAGE_TAGS:
        value = KeyTextTransform(tag, "label")
        similarity = TrigramSimilarity(value, q)
        rows = rows.annotate(**{f"sim_{tag}": similarity})
        scores.append(f"sim_{tag}")
        match |= Q(**{f"sim_{tag}__gt": MIN_SIMILARITY})
        rows = rows.annotate(**{f"text_{tag}": value})
        match |= Q(**{f"text_{tag}__icontains": text})
    found = (
        rows.filter(match)
        .annotate(score=Greatest(*scores))
        .order_by("-score", "text_en", "public_id")[:limit]
    )
    return [
        {
            "id": row.public_id,
            "type": kind,
            "subtype": getattr(row, subtype) if subtype else None,
            "name": row.label,
            "slug": _slug(kind, row),
            "url": row.original_url if kind == "source" else None,  # the real link
            "score": row.score,
        }
        for row in found
    ]


def _slug(kind: str, row: Any) -> str | None:
    if kind == "source":
        return str(row.hash12) if row.hash12 else None
    return str(row.slug) if getattr(row, "slug", None) else None


def search(q: str, kind: str | None, limit: int) -> list[dict[str, Any]]:
    text = check_query(q, kind)
    kinds = [k for k in KIND_ORDER if not kind or k == kind]
    results: list[dict[str, Any]] = []
    for each in kinds:
        results += _matches_of_kind(q, text, each, limit)
        if len(results) >= limit:
            break
    return results[:limit]
