"""The open data release (issue #77)."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.test import Client
from frictionless import Package, system

from pap.api.tests import pages
from pap.api.tests.test_link_only_sources import load

pytestmark = [pytest.mark.db, pytest.mark.django_db]


@pytest.fixture(autouse=True)
def _folder(settings: Any, tmp_path: Path) -> None:
    settings.MEDIA_DIR = str(tmp_path / "media")
    settings.MEDIA_BASE_URL = "https://media.example.test"
    settings.RELEASE_LICENCE = "ODbL-1.0"


def build(version: str, *more: str) -> None:
    call_command("build_release", version, "--database", "default", *more)


def table(folder: Path, name: str) -> list[dict[str, str]]:
    with (folder / "data" / f"{name}.csv").open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def test_a_release_is_valid_and_listed(client: Client, tmp_path: Path) -> None:
    assert pages.get(client, "releases")["data"] == []
    load(tmp_path / "in")
    build("2031-08")
    folder = tmp_path / "media" / "releases" / "2031-08"

    with system.use_context(trusted=True):
        report = Package(source=str(folder / "datapackage.json")).validate()
    assert report.valid, report.flatten(["type", "message"])
    for line in (folder / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, path = line.split(maxsplit=1)
        assert hashlib.sha256((folder / path).read_bytes()).hexdigest() == digest
    for name in ("README.md", "LICENSE.txt", "ATTRIBUTION.md"):
        assert (folder / name).stat().st_size

    (release,) = pages.get(client, "releases")["data"]
    assert release["version"] == "2031-08" and release["licence"]["code"] == "ODbL-1.0"
    assert release["package_url"].startswith("https://media.example.test/releases/2031-08/")
    people = next(f for f in release["files"] if f["name"] == "people")
    assert people["rows"] == len(table(folder, "people")) > 0
    assert table(folder, "changes") == []

    build("2031-09")
    newest = pages.get(client, "releases")["data"][0]
    assert (newest["version"], newest["previous_version"]) == ("2031-09", "2031-08")


def test_link_only_sources_stay_out(tmp_path: Path) -> None:
    load(tmp_path / "open")
    build("2031-08")
    folder = tmp_path / "media" / "releases"
    cited = {c["source_id"] for c in table(folder / "2031-08", "claims")}
    listed = {s["id"] for s in table(folder / "2031-08", "sources")}
    assert cited and cited <= listed


def test_a_link_only_source_is_in_no_file(tmp_path: Path) -> None:
    load(tmp_path / "in", "SRC-0005")
    build("2031-08")
    folder = tmp_path / "media" / "releases" / "2031-08"
    text = "".join(p.read_text(encoding="utf-8") for p in folder.rglob("*") if p.is_file())
    assert "Clean the river" not in text  # a promise only that source gives


def test_no_rating_photo_or_private_column(tmp_path: Path) -> None:
    load(tmp_path / "in")
    build("2031-08")
    folder = tmp_path / "media" / "releases" / "2031-08"
    package = json.loads((folder / "datapackage.json").read_text(encoding="utf-8"))
    names = {f["name"] for r in package["resources"] for f in r["schema"]["fields"]}
    assert not {n for n in names if "photo" in n or "rating" in n or "email" in n}
    assert not names & {"created_by", "recorded_by", "fact_refs", "search_key"}


def test_nothing_is_published_without_a_licence(settings: Any, tmp_path: Path) -> None:
    load(tmp_path / "in")
    settings.RELEASE_LICENCE = ""
    with pytest.raises(CommandError, match="licence"):
        build("2031-08")
    build("2031-08", "--check")
    assert not list((tmp_path / "media").glob("releases/2031-08"))


def test_a_release_is_never_changed(tmp_path: Path) -> None:
    load(tmp_path / "in")
    build("2031-08")
    with pytest.raises(CommandError, match="never changed"):
        build("2031-08")
    with pytest.raises(CommandError, match="version"):
        build("august")


def test_changes_are_told_from_the_claims_of_the_release_before(tmp_path: Path) -> None:
    """A claim is listed as new because the release before does not hold it, whatever its time:
    an upload still running at that release began before it."""
    load(tmp_path / "in")
    build("2031-08")
    folder = tmp_path / "media" / "releases"
    path = folder / "2031-08" / "data" / "claims.csv"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join(lines[:-1]), encoding="utf-8")  # as if it was not saved yet
    build("2031-09")
    [change] = table(folder / "2031-09", "changes")
    assert change["claim_id"] == lines[-1].split(",")[0]
    (folder / "2031-09" / "data" / "claims.csv").unlink()
    with pytest.raises(CommandError, match="to compare with"):
        build("2031-10")
