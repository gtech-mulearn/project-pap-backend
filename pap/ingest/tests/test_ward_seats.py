"""The upload report names wards in more than two Assembly seats (website issue #99)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pap.api.tests import pages

LINE = "wards in more than two Assembly seats: "
BODY = "Testtown Municipality"


def _rows(ward_seats: list[str]) -> dict[str, Any]:
    """A town in three Assembly seats, with one ward mapped to `ward_seats`."""
    rows = pages.rows()
    first = next(r for r in rows["Seats"] if r["seat_type"].startswith("Assembly"))
    whole = rows["Seat and ward overlap"][0]
    seats = [whole["assembly_seat"]]
    for number in (78, 79):
        name = f"Testac {number}"
        rows["Seats"].append(
            {**first, "row_ref": f"SEAT-00{number}", "eci_number": number, "name_en": name}
        )
        seats.append(f"{number} {name}")
    mapped = [(None, seat) for seat in seats] + [(3, seats[int(i)]) for i in ward_seats]
    rows["Seat and ward overlap"] = [
        {
            **whole,
            "row_ref": f"OVL-{n:04d}",
            "ward_number": ward,
            "assembly_seat": seat,
            "overlap_kind": "Part",
        }
        for n, (ward, seat) in enumerate(mapped, 1)
    ]
    return rows


@pytest.mark.db
def test_a_ward_without_its_own_seat_is_reported(tmp_path: Path, db: None) -> None:
    """It takes all three seats of its town, so its page would list three MLAs."""
    report = pages.load(tmp_path, _rows([]))
    assert LINE + "1\n" in report
    assert "ward:3: 3 seats" in report


@pytest.mark.db
@pytest.mark.parametrize("ward_seats", [["0"], ["0", "2"]])
def test_a_ward_in_one_or_two_seats_is_fine(
    tmp_path: Path, db: None, ward_seats: list[str]
) -> None:
    report = pages.load(tmp_path, _rows(ward_seats))
    assert LINE + "0\n" in report
    assert "ward:3: " not in report
