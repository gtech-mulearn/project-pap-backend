"""Scores of public works, 1 to 10. Public opinion: never read by a status, total or export."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.utils import timezone

from pap.db.models import Entity, Reader, WorkCurrent, WorkRating
from pap.reader import service, switches
from pap.util.opinion import summary
from pap.util.response import bad_field, not_found

LOWEST, HIGHEST = 1, 10


def _answer(db: str, reader: Reader, work_id: UUID) -> dict[str, Any]:
    mine = (
        WorkRating.objects.using(db)
        .filter(reader_id=reader.id, work_id=work_id)
        .values_list("score", flat=True)
        .first()
    )
    return {"mine": mine, **summary(work_id, db)}


def _published(db: str, public_id: str) -> UUID:
    """A work on the site now (a withdrawn work has no published row)."""
    found = (
        WorkCurrent.objects.using(db)
        .filter(public_id=public_id)
        .values_list("entity_id", flat=True)
        .first()
    )
    if found is None:
        raise not_found("work")
    return UUID(str(found))


def read(reader: Reader, public_id: str) -> dict[str, Any]:
    db = service.alias()
    return _answer(db, reader, _published(db, public_id))


def rate(reader: Reader, public_id: str, score: Any) -> dict[str, Any]:
    """Give or change one's score. Two taps at once leave one row (the later score)."""
    db = service.alias()
    service.may_send(reader, switches.RATINGS)
    if type(score) is not int or not LOWEST <= score <= HIGHEST:
        raise bad_field("score", f"score must be a whole number from {LOWEST} to {HIGHEST}")
    work_id = _published(db, public_id)
    WorkRating.objects.using(db).bulk_create(
        [WorkRating(work_id=work_id, reader_id=reader.id, score=score, updated_at=timezone.now())],
        update_conflicts=True,
        unique_fields=["reader", "work"],
        update_fields=["score", "updated_at"],
    )
    service.used(db, reader)
    return _answer(db, reader, work_id)


def remove(reader: Reader, public_id: str) -> dict[str, Any]:
    """Take one's score back. Always allowed: even switched off, or on a withdrawn work."""
    db = service.alias()
    work_id = (
        Entity.objects.using(db)
        .filter(public_id=public_id, entity_type_code="work")
        .values_list("id", flat=True)
        .first()
    )
    if work_id is None:
        raise not_found("work")
    WorkRating.objects.using(db).filter(reader_id=reader.id, work_id=work_id).delete()
    return _answer(db, reader, work_id)
