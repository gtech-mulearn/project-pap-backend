"""Unit tests for database/tools (no database needed)."""

import pytest
from _common import ToolError, checksum, discover_alters
from apply import verify_history
from check_models import expected_type
from snapshot import normalise


def write(path, text=""):
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def alters(tmp_path):
    for n, name in [(1, "extensions"), (2, "places")]:
        write(tmp_path / f"{n:04d}_{name}.sql", f"-- {name}\n")
        write(tmp_path / f"{n:04d}_{name}.rollback.sql")
    return tmp_path


def test_discovers_alters_in_order(alters):
    found = discover_alters(alters)
    assert [a.version for a in found] == ["0001", "0002"]
    assert found[1].rollback_path.name == "0002_places.rollback.sql"


def test_real_alters_are_valid():
    assert discover_alters()[0].name == "extensions"


def test_missing_rollback_is_rejected(alters):
    write(alters / "0003_works.sql")
    with pytest.raises(ToolError, match=r"missing 0003_works\.rollback\.sql"):
        discover_alters(alters)


def test_gap_in_numbering_is_rejected(alters):
    write(alters / "0004_works.sql")
    write(alters / "0004_works.rollback.sql")
    with pytest.raises(ToolError, match="expected version 0003"):
        discover_alters(alters)


def test_bad_name_is_rejected(alters):
    write(alters / "0003-Works.sql")
    with pytest.raises(ToolError, match="must be named"):
        discover_alters(alters)


def test_orphan_rollback_is_rejected(alters):
    write(alters / "0003_works.rollback.sql")
    with pytest.raises(ToolError, match="without a matching alter"):
        discover_alters(alters)


def test_checksum_ignores_line_endings(tmp_path):
    lf = tmp_path / "lf.sql"
    crlf = tmp_path / "crlf.sql"
    lf.write_bytes(b"SELECT 1;\nSELECT 2;\n")
    crlf.write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    assert checksum(lf) == checksum(crlf)


def test_edited_applied_alter_is_refused(alters):
    found = discover_alters(alters)
    with pytest.raises(ToolError, match="changed after it was applied"):
        verify_history(found, {"0001": "0" * 64})


def test_missing_applied_alter_is_refused(alters):
    found = discover_alters(alters)
    with pytest.raises(ToolError, match="file is missing"):
        verify_history(found, {"0009": "0" * 64})


def test_pending_alters_are_returned(alters):
    found = discover_alters(alters)
    pending = verify_history(found, {"0001": found[0].checksum})
    assert [a.version for a in pending] == ["0002"]


def test_snapshot_normalise_strips_run_specific_lines():
    dump = (
        "--\r\n-- Dumped from database version 16.6\r\n-- Dumped by pg_dump version 16.6\r\n"
        "\\restrict abc123\r\nCREATE TABLE t (id int);\r\n\r\n\r\n\r\n\\unrestrict abc123\r\n"
    )
    assert normalise(dump) == "--\nCREATE TABLE t (id int);\n"


@pytest.mark.parametrize(
    ("db_type", "expected"),
    [
        ("varchar(150)", ("character varying", 150)),
        ("integer", ("integer", None)),
        ("timestamp with time zone", ("timestamp with time zone", None)),
        ("numeric(14, 2)", ("numeric", None)),
        ('smallint CHECK ("x" >= 0)', ("smallint", None)),
        ("geometry(MULTIPOLYGON,4326)", (None, None)),
    ],
)
def test_expected_type(db_type, expected):
    assert expected_type(db_type) == expected
