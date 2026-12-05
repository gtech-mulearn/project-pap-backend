"""The claim hash chain: recomputed hashes catch what the database trigger cannot."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from pap.ingest.ledger import check_chain, claim_hash

ENTITY = UUID("01900000-0000-7000-8000-000000000001")
SOURCE = UUID("01900000-0000-7000-8000-0000000000aa")


def _claim(seq: int, value: str, prev: bytes | None, supersedes: UUID | None) -> dict[str, Any]:
    claim_id = UUID(f"01900000-0000-7000-8000-00000000010{seq}")
    fields: dict[str, Any] = {
        "claim_id": claim_id,
        "state_code": "kl",
        "entity_id": ENTITY,
        "field_key": "name.en",
        "value": value,
        "valid_from": date(2026, 1, 1),
        "valid_to": None,
        "source_record_id": SOURCE,
        "source_locator": {"page": seq},
        "source_kind_code": "official_document",
        "supersedes_claim_id": supersedes,
        "schema_version": "1.0.0",
        "publishable": True,
        "chain_seq": seq,
        "prev_hash": prev,
    }
    digest = claim_hash(**fields)
    row = {key: fields[key] for key in fields if key != "claim_id"}
    return {"id": claim_id, **row, "hash": digest}


def _chain() -> list[dict[str, Any]]:
    first = _claim(1, "A. Person", None, None)
    second = _claim(2, "A. B. Person", first["hash"], first["id"])
    return [first, second]


def test_a_correct_chain_has_no_problems() -> None:
    assert check_chain(_chain()) == []


def test_malayalam_values_hash_the_same_way_twice() -> None:
    one = _claim(1, "എ. പേഴ്സൺ", None, None)
    assert one["hash"] == _claim(1, "എ. പേഴ്സൺ", None, None)["hash"]


def test_a_hash_that_is_not_the_hash_of_the_fields_is_reported() -> None:
    rows = _chain()
    rows[1]["hash"] = b"\x00" * 32  # right length, wrong content: the trigger accepts this
    problems = check_chain(rows)
    assert len(problems) == 1 and "stored hash" in problems[0]


def test_a_changed_value_is_reported() -> None:
    rows = _chain()
    rows[0]["value"] = "Someone Else"
    problems = check_chain(rows)
    assert len(problems) == 1
    assert "#1" in problems[0] and "stored hash" in problems[0]


def test_a_broken_link_is_reported() -> None:
    rows = _chain()
    rows[1]["prev_hash"] = b"\x11" * 32
    assert any("prev_hash" in line for line in check_chain(rows))


def test_a_second_chain_starts_fresh() -> None:
    other = _claim(1, "Another", None, None)
    other["field_key"] = "name.ml"
    other["hash"] = claim_hash(
        claim_id=other["id"],
        **{k: v for k, v in other.items() if k not in ("id", "hash")},
    )
    assert check_chain([*_chain(), other]) == []
