"""Rule 10 on every endpoint: no published value cites a link-only source, every cited source
opens at /records/, and `clear_sources` brings a source's facts back."""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client

from pap.api.tests import pages
from pap.db.models import SourceRecord
from pap.ingest.ledger import verify_chain

pytestmark = [pytest.mark.db, pytest.mark.django_db]

LISTS = (
    ("people", "people"),
    ("parties", "parties"),
    ("manifestos", "manifestos"),
    ("promises", "promises"),
    ("works", "works"),
    ("elections", "elections"),
    ("changes", None),
)
PLACES = (pages.AC77, pages.PC12, pages.BODY, pages.WARD3)
SOURCES = tuple(f"SRC-000{n}" for n in range(1, 9))
REASON = "Test owner decision, 22 Dec 2026"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


def load(tmp_path: Path, *link_only: str) -> None:
    data = pages.rows()
    for row in data["Sources"]:
        if row["row_ref"] in link_only:
            row["link_only"] = "Yes"
    tmp_path.mkdir(exist_ok=True)
    pages.load(tmp_path, data)


def crawl(client: Client) -> dict[str, Any]:
    """Every list, every record it names, every place page and a search."""
    found: dict[str, Any] = {}
    for path, detail in LISTS:
        response = client.get(f"/api/v1/{path}", {"limit": 100})
        assert response.status_code == 200, (path, response.content)
        found[path] = response.json()
        for item in found[path]["data"] if detail else ():
            if item.get("id"):
                url = f"{detail}/{quote(item['id'], safe='')}"
                found[url] = pages.get(client, url)
    for place in PLACES:
        for tail in ("", "/representatives", "/terms"):
            response = client.get(f"/api/v1/places/{place}{tail}")
            assert response.status_code in (200, 404), (place, tail, response.content)
            if response.status_code == 200:
                found[f"places/{place}{tail}"] = response.json()
        for topic in ("promises", "works", "funds", "overview"):
            response = client.get(f"/api/v1/{topic}", {"place": place})
            assert response.status_code in (200, 400, 404), (topic, place, response.content)
            if response.status_code == 200:
                found[f"{topic} of {place}"] = response.json()
    found["search"] = pages.get(client, "search", q="Test")
    return found


def cited(answer: Any) -> Iterator[str]:
    """Every source a fact in the answer cites."""
    if isinstance(answer, dict):
        if "claim_id" in answer and isinstance(answer.get("source"), str):
            yield answer["source"]
        for item in answer.values():
            yield from cited(item)
    elif isinstance(answer, list):
        for item in answer:
            yield from cited(item)


def broken_citations(client: Client, answers: dict[str, Any]) -> list[tuple[str, str]]:
    opens: dict[str, bool] = {}
    out = []
    for path, answer in answers.items():
        for hash12 in set(cited(answer)):
            if hash12 not in opens:
                opens[hash12] = client.get(f"/api/v1/records/{hash12}").status_code == 200
            if not opens[hash12]:
                out.append((path, hash12))
    return out


def link_only_hashes() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT s.hash12 FROM source_current s JOIN source_record r ON r.id = s.entity_id "
            "WHERE NOT r.publishable ORDER BY 1"
        )
        return [row[0] for row in cursor.fetchall()]


def clear(*hashes: str, check: bool = False) -> str:
    out = io.StringIO()
    call_command("clear_sources", *hashes, reason=REASON, check=check, stdout=out)
    return out.getvalue()


def values(answer: Any) -> Any:
    """An answer without what a restated claim changes: claim IDs and times."""
    if isinstance(answer, dict):
        skip = ("claim_id", "last_updated", "as_of", "recorded_at", "updated_at")
        return {k: values(v) for k, v in answer.items() if k not in skip}
    return [values(v) for v in answer] if isinstance(answer, list) else answer


@pytest.mark.parametrize("source", SOURCES)
def test_no_answer_cites_a_link_only_source(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    load(tmp_path, source)
    assert len(link_only_hashes()) == 1
    pages.read_after_load(monkeypatch)
    answers = crawl(client)
    assert any(True for a in answers.values() for _ in cited(a))  # the crawl does see facts
    assert broken_citations(client, answers) == []


def test_a_source_made_link_only_later_leaves_every_page(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    load(tmp_path)
    load(tmp_path / "again", *SOURCES)
    pages.read_after_load(monkeypatch)
    answers = crawl(client)
    assert broken_citations(client, answers) == []
    assert answers["promises"]["data"] == []


def test_clearing_a_source_brings_its_facts_back(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    load(tmp_path, "SRC-0005")
    hidden = link_only_hashes()
    with monkeypatch.context() as patch:
        pages.read_after_load(patch)
        assert pages.get(client, "promises")["data"] == []

    assert "nothing was written" in clear(*hidden, check=True)
    assert link_only_hashes() == hidden

    assert "1 source(s) cleared" in clear(*hidden)
    assert link_only_hashes() == []
    again = clear(*hidden)
    assert "0 claim(s) restated" in again and "already cleared" in again

    pages.read_after_load(monkeypatch)
    promises = pages.get(client, "promises")["data"]
    assert [p["text"]["value"] for p in promises] == [
        {"en": "Build 500 homes"},
        {"en": "Clean the river"},
    ]
    assert {p["text"]["source"] for p in promises} == set(hidden)
    assert broken_citations(client, crawl(client)) == []
    assert verify_chain(connection.cursor()) == []


def test_cleared_pages_are_the_pages_of_a_source_never_link_only(
    client: Client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything a link-only load hides is back after clearing, with nothing lost."""
    load(tmp_path, *SOURCES)
    clear(*link_only_hashes())
    with monkeypatch.context() as patch:
        pages.read_after_load(patch)
        before = crawl(client)
    load(tmp_path / "again")  # says "No": rewrites every row from a clean sheet
    pages.read_after_load(monkeypatch)
    after = crawl(client)
    before.pop("changes")
    after.pop("changes")
    assert values(before) == values(after)


def test_a_cleared_source_stays_cleared_when_an_old_sheet_is_loaded(
    client: Client, tmp_path: Path
) -> None:
    load(tmp_path, "SRC-0005")
    clear(*link_only_hashes())
    load(tmp_path / "again", "SRC-0005")
    assert link_only_hashes() == []


def test_unknown_sources_are_refused(tmp_path: Path) -> None:
    load(tmp_path, "SRC-0005")
    with pytest.raises(CommandError, match="0 sources"):
        clear(*link_only_hashes(), "000000000000")
    assert SourceRecord.objects.filter(publishable=False).count() == 1  # nothing half done


def test_a_load_matches_names_it_may_not_publish(client: Client, tmp_path: Path) -> None:
    """The loader finds seats, parties and people by name. A name only a link-only source
    gives is hidden from the pages, not from the loader: nothing is skipped or added twice."""

    def counts() -> dict[str, int]:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT entity_type_code, count(*) FROM entity "
                "WHERE entity_type_code <> 'source_record' GROUP BY 1"
            )
            return dict(cursor.fetchall())

    load(tmp_path, *SOURCES)
    first = counts()
    assert first["work"] == 1 and first["work_place"] == 3
    data = pages.rows()
    for row in data["Sources"]:
        row["link_only"] = "Yes"
    data["Representatives"][0]["start_kind"] = "By-election"  # another file, same people
    (tmp_path / "again").mkdir()
    pages.load(tmp_path / "again", data)
    assert counts() == first
    assert pages.get(client, "promises")["data"] == []
