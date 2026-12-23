"""The average score of a work, calculated on each read and never stored (rule 5)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.db.models import Avg, Count

from pap.db.models import WorkRating


def summary(work_id: UUID, alias: str = "default") -> dict[str, Any]:
    """`average` is null (never 0) when nobody has rated the work."""
    found = (
        WorkRating.objects.using(alias)
        .filter(work_id=work_id, is_counted=True)
        .aggregate(average=Avg("score"), count=Count("score"))
    )
    average = found["average"]
    return {
        "average": round(float(average), 1) if average is not None else None,
        "count": found["count"],
        "out_of": 10,
    }
