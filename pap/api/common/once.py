"""Work something out once for a row that is being shown.

The parts of a person's page need the same lists: elections, manifestos, merged IDs. Each part
asks for what it needs, and the first answer is kept on the row itself. A row is read from the
database for one request and dropped after it, so nothing kept here can become out of date.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

from django.db.models import Model


def once[T](row: Model, name: str, work: Callable[[], T]) -> T:
    """The result of `work`, kept on the row under `name`. Callers must not change it."""
    kept = row.__dict__.setdefault("_once", {})
    if name not in kept:
        kept[name] = work()
    return cast(T, kept[name])
