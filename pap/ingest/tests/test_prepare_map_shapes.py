"""The draft map's pieces become one whole shape for each place (made-up squares)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

pytestmark = [pytest.mark.db, pytest.mark.django_db]


def piece(x: float, **properties: Any) -> dict[str, Any]:
    ring = [[x, 9.9], [x + 0.01, 9.9], [x + 0.01, 9.91], [x, 9.91], [x, 9.9]]
    geometry = {"type": "Polygon", "coordinates": [ring]}
    return {"type": "Feature", "properties": properties, "geometry": geometry}


def ward(x: float, number: int, split: bool = False) -> dict[str, Any]:
    return piece(x, lsg_code="G07001", ward_no=number, ward_name=f"W{number}", is_split=split)


def prepare(folder: Path, level: str, *features: Any, **options: Any) -> tuple[list[Any], str]:
    source, output = folder / "in.geojson", folder / "out.geojson"
    source.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    said = io.StringIO()
    call_command(
        "prepare_map_shapes", str(source), str(output), level=level, stdout=said, **options
    )
    return json.loads(output.read_text(encoding="utf-8"))["features"], said.getvalue()


def test_the_pieces_of_a_ward_are_joined_and_a_lone_piece_is_marked(tmp_path: Path) -> None:
    out, said = prepare(
        tmp_path, "ward", ward(76.28, 1, True), ward(76.29, 1, True), ward(76.30, 2),
        ward(76.31, 3, True),
    )  # fmt: skip
    assert [f["properties"]["ward_number"] for f in out] == [1, 2, 3]
    assert [f["properties"]["is_partial"] for f in out] == [False, False, True]
    whole = out[0]["geometry"]
    assert whole["type"] == "MultiPolygon" and len(whole["coordinates"]) == 1
    assert "1 place(s) joined" in said and "W3" in said


def test_a_local_body_is_whole_when_all_its_wards_are_there(tmp_path: Path) -> None:
    def body(x: float, code: str, held: int) -> dict[str, Any]:
        return piece(
            x, lsg_code=code, lsg_name=code, is_partial=True, wards_in_segment=held, wards_total=10
        )

    out, _ = prepare(tmp_path, "local_body", body(76.1, "A", 6), body(76.11, "A", 4),
                     body(76.3, "B", 9))  # fmt: skip
    assert {f["properties"]["sec_code"]: f["properties"]["is_partial"] for f in out} == {
        "A": False,
        "B": True,
    }


def test_seats_get_their_id_and_nothing_is_overwritten(tmp_path: Path) -> None:
    seat = piece(76.2, ac_no=77, ac_name="Test")
    with pytest.raises(CommandError, match="year"):
        prepare(tmp_path, "ac", seat)
    out, _ = prepare(tmp_path, "ac", seat, year=2008)
    assert out[0]["properties"]["place_id"].endswith("state:kl/delimitation:2008/ac:77")
    with pytest.raises(CommandError, match="exists"):
        prepare(tmp_path, "ac", seat, year=2008)
