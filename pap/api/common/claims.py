"""Reading records that have no `*_current` row (their values are claims only).

`published_facts()` returns every published field of a record, keyed as the loader wrote
it: plain keys ("filed_on") and per-language keys ("occupation.en", "occupation.ml").
These helpers turn them into the API's fact objects, and describe a source record as the
evidence cards on the site show it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from pap.api.common.facts import EntityFacts
from pap.db.models import SourceCurrent, SourceRecord


def raw(found: EntityFacts | None, key: str) -> Any:
    """The plain value of one field (no citation), or None."""
    return None if found is None else found.facts.get(key)


def text_value(found: EntityFacts | None, key: str) -> dict[str, str] | None:
    """A language map built from the per-language fields key.en, key.ml ... (rule 8)."""
    if found is None:
        return None
    prefix = f"{key}."
    texts = {k[len(prefix) :]: v for k, v in found.facts.items() if k.startswith(prefix) and v}
    return texts or None


def fact(facts: Any, found: EntityFacts | None, key: str) -> dict[str, Any] | None:
    """One field as a fact object (value with its citation), or None when not published."""
    if found is None or key not in found.facts:
        return None
    return facts(found.facts[key], found.refs.get(key))  # type: ignore[no-any-return]


def text_fact(facts: Any, found: EntityFacts | None, key: str) -> dict[str, Any] | None:
    """A language map as one fact, cited by its English claim (else any language)."""
    texts = text_value(found, key)
    if not texts or found is None:
        return None
    ref = found.refs.get(f"{key}.en") or next(
        (found.refs[f"{key}.{lang}"] for lang in texts if f"{key}.{lang}" in found.refs), None
    )
    return facts(texts, ref)  # type: ignore[no-any-return]


def first_source(found: EntityFacts | None) -> str | None:
    """The short ID (hash12) of a source the record's fields cite."""
    if found is None:
        return None
    for ref in found.refs.values():
        if ref.get("source"):
            return str(ref["source"])
    return None


def source_cards(
    source_ids: Iterable[UUID | None] = (), hashes: Iterable[str | None] = ()
) -> dict[Any, dict[str, Any]]:
    """Evidence cards ("Work order · Kerala Water Authority · KWA/ALV/WO/2026/88 · View"),
    keyed by source entity ID and by hash12. Restricted (link-only, not publishable) sources
    are left out, as on the source record page."""
    ids = {i for i in source_ids if i}
    wanted = {h for h in hashes if h}
    if not ids and not wanted:
        return {}
    rows = SourceCurrent.objects.filter(
        entity_id__in=SourceRecord.objects.filter(publishable=True).values("id")
    )
    if ids and wanted:
        rows = rows.filter(entity_id__in=ids) | rows.filter(hash12__in=wanted)
    elif ids:
        rows = rows.filter(entity_id__in=ids)
    else:
        rows = rows.filter(hash12__in=wanted)
    out: dict[Any, dict[str, Any]] = {}
    for row in rows:
        card = source_card(row)
        out[row.entity_id] = card
        if row.hash12:
            out[row.hash12] = card
    return out


def source_card(row: SourceCurrent) -> dict[str, Any]:
    return {
        "id": row.hash12,
        "type": row.record_type_code,
        "title": row.title,
        "issued_by": row.issuer_name,
        "official_reference": row.official_reference,
        "document_on": row.document_on,
        "source_url": row.original_url,
    }
