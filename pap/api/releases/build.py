"""Build one open data release: CSV tables, a data package, the licence, credits and checksums.

Everything is read as the public API reads it, through the public database login, so a private
column cannot get in. Left out on purpose:
- every source that is link only, and every value that cites one;
- readers' ratings and messages (public opinion is not part of the record);
- photos (their licences are not settled) and shapes (the map's rules forbid a download).

A release is never changed once it is built: a correction goes into the next one.
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.db import connections, models, transaction
from django.utils import timezone

from pap.api.changes.helpers import is_correction, public_claims
from pap.api.common.facts import live, published_facts, verified_claim_ids
from pap.api.releases.constants import (
    ATTRIBUTION,
    CHECKSUMS,
    LICENCES,
    LICENSE,
    NAME,
    PACKAGE,
    README,
    TABLES,
    TIME_FORMAT,
)
from pap.api.releases.helpers import folder as releases_folder
from pap.db.models import CurrentProjection, Entity, PersonRedirect, SourceCurrent, SourceRecord
from pap.shared.constants import API_SCHEMA_VERSION, LANGUAGES, WITHDRAWN

NOT_EXPORTED = frozenset({"fact_refs", "photo_file", "search_key", "public_id", "boundary"})
TYPES: tuple[tuple[type[Any], str], ...] = (
    (models.BooleanField, "boolean"),
    (models.IntegerField, "integer"),  # and the small and big ones
    (models.DecimalField, "number"),
    (models.DateTimeField, "datetime"),
    (models.DateField, "date"),
)
CHUNK = 5000


class ReleaseError(Exception):
    """The release was not built; nothing was left behind."""


@dataclass
class Table:
    name: str
    title: str
    fields: list[dict[str, str]]
    rows: list[list[Any]]


def build(
    folder: Path, version: str, licence: str, previous: dict[str, Any] | None, using_hashes: str
) -> dict[str, Any]:
    """Write the release into `folder` (which must not exist) and return its data package."""
    if licence not in LICENCES:
        raise ReleaseError(f"licence must be one of: {', '.join(LICENCES)}")
    if folder.exists():
        raise ReleaseError(f"{folder} is there already; a release is never changed")
    connection = connections["default"]
    outside = not connection.in_atomic_block
    before = _released_claims(folder, previous)
    folder.mkdir(parents=True)
    try:
        with transaction.atomic():
            if outside:  # one view of the data for every table, whatever is loaded meanwhile
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cutoff = timezone.now()
            tables = list(_tables(cutoff, before))
        return _write(folder, version, licence, tables, cutoff, previous, using_hashes)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _released_claims(folder: Path, previous: dict[str, Any] | None) -> set[str] | None:
    """The claim IDs in the release before (None for the first release). What is new is told
    from these and not from the time: a claim carries the time its upload began, so an upload
    that was still running at the last release would never be listed as new."""
    if previous is None:
        return None
    for root in (folder.parent, releases_folder()):
        path = root / previous["version"] / "data" / "claims.csv" if root else None
        if path and path.is_file():
            with path.open(encoding="utf-8", newline="") as file:
                return {row["id"] for row in csv.DictReader(file)}
    raise ReleaseError(f"release {previous['version']} has no claims.csv to compare with")


# ---------------------------------------------------------------- tables


def _tables(cutoff: datetime, before: set[str] | None) -> Iterator[Table]:
    ids: dict[UUID, str] = dict(Entity.objects.values_list("id", "public_id"))
    for name, title, model in TABLES:
        yield _records(name, title, model, ids)
    yield Table(
        "merged_people",
        "People recorded twice: the old ID and the ID that was kept",
        _fields(retired_id="string", kept_id="string"),
        sorted(
            [ids.get(old), ids.get(kept)]
            for old, kept in PersonRedirect.objects.values_list(
                "retired_person_id", "target_person_id"
            )
        ),
    )
    yield _sources()
    yield _claims(ids, cutoff)
    yield _changes(ids, cutoff, before)


def _fields(**columns: str) -> list[dict[str, str]]:
    return [
        {"name": name, "type": kind, **({"format": TIME_FORMAT} if kind == "datetime" else {})}
        for name, kind in columns.items()
    ]


def _records(name: str, title: str, model: type[models.Model], ids: dict[UUID, str]) -> Table:
    """One row per record of one kind, with its public ID first."""
    current = issubclass(model, CurrentProjection)
    rows = list(model._default_manager.all() if current else live(model._default_manager.all()))
    keys = {row.pk: ids[row.pk] for row in rows}
    rows.sort(key=lambda row: keys[row.pk])
    columns: list[tuple[str, str, Any]] = [("id", "string", lambda row: keys[row.pk])]
    for f in model._meta.concrete_fields:
        if not f.primary_key and f.name not in NOT_EXPORTED:
            columns += _columns(f, [getattr(row, f.attname) for row in rows], ids)
    if not current:  # its values are claims, not columns
        facts = {k: v.facts for k, v in _facts([row.pk for row in rows]).items()}
        taken = {c[0] for c in columns}
        for key in sorted({k for found in facts.values() for k in found} - taken):
            columns.append((key, "string", _fact(facts, key)))
    return Table(
        name,
        title,
        _fields(**{column: kind for column, kind, _ in columns}),
        [[_cell(read(row)) for _, _, read in columns] for row in rows],
    )


def _columns(f: Any, values: list[Any], ids: dict[UUID, str]) -> list[tuple[str, str, Any]]:
    name = f.attname
    if isinstance(f, models.ForeignKey):
        return [(name, "string", lambda row: ids.get(getattr(row, name)))]
    if isinstance(f, ArrayField):
        return [(name, "array", lambda row: [ids.get(i, str(i)) for i in getattr(row, name) or []])]
    if isinstance(f, models.JSONField):
        texts = [v for v in values if v is not None]
        if all(isinstance(v, dict) and set(v) <= set(LANGUAGES) for v in texts):
            return [
                (f"{name}.{tag}", "string", lambda row, t=tag: (getattr(row, name) or {}).get(t))
                for tag in LANGUAGES
            ]
        return [(name, "any", lambda row: _json(getattr(row, name)))]
    kind = next((code for cls, code in TYPES if isinstance(f, cls)), "string")
    return [(name, kind, lambda row: getattr(row, name))]


def _fact(facts: dict[UUID, dict[str, Any]], key: str) -> Any:
    return lambda row: _text(facts.get(row.pk, {}).get(key))


def _facts(entity_ids: list[UUID]) -> dict[UUID, Any]:
    out: dict[UUID, Any] = {}
    for start in range(0, len(entity_ids), CHUNK):
        out.update(published_facts(entity_ids[start : start + CHUNK]))
    return out


def _sources() -> Table:
    open_sources = SourceRecord.objects.filter(publishable=True).values("id")
    rows = SourceCurrent.objects.filter(entity_id__in=open_sources).order_by("hash12")
    return Table(
        "sources",
        "Every document the facts cite",
        _fields(
            id="string",
            record_type="string",
            title="string",
            issuer="string",
            document_on="date",
            url="string",
            licence_code="string",
        ),
        [
            [
                r.hash12,
                r.record_type_code,
                _one(r.title),
                _one(r.issuer_name),
                _cell(r.document_on),
                r.original_url,
                r.licence_code,
            ]
            for r in rows
        ],
    )


def _claims(ids: dict[UUID, str], cutoff: datetime) -> Table:
    claims = list(
        public_claims().filter(created_at__lte=cutoff).select_related("entity").order_by("id")
    )
    hashes = dict(SourceCurrent.objects.values_list("entity_id", "hash12"))
    checked = verified_claim_ids(c.id for c in claims)
    return Table(
        "claims",
        "Every published value of every field, old and new, with its source",
        _fields(
            id="string",
            record_id="string",
            record_type="string",
            field="string",
            value="any",
            valid_from="date",
            valid_to="date",
            source_id="string",
            replaces="string",
            checked="boolean",
            recorded_at="datetime",
        ),
        [
            [
                str(c.id),
                ids[c.entity_id],
                c.entity.entity_type_code,
                c.field_key,
                _json(c.value),
                _cell(c.valid_from),
                _cell(c.valid_to),
                hashes.get(c.source_record_id),
                _cell(c.supersedes_claim_id),
                _cell(str(c.id) in checked),
                _cell(c.created_at),
            ]
            for c in claims
        ],
    )


def _changes(ids: dict[UUID, str], cutoff: datetime, before: set[str] | None) -> Table:
    """What is new since the release before; empty in the first one, where everything is new."""
    rows: list[list[Any]] = []
    if before is not None:
        found = public_claims().filter(created_at__lte=cutoff)
        found = found.annotate(corrects=is_correction())
        for c in found.order_by("id"):
            if str(c.id) in before:
                continue
            if c.field_key == WITHDRAWN:
                kind = "retired" if c.value in (True, "true") else "restored"
            else:
                kind = "changed" if c.corrects else "added"
            rows.append([kind, ids[c.entity_id], c.field_key, str(c.id), _cell(c.created_at)])
    return Table(
        "changes",
        "Values added, changed or retired since the release before",
        _fields(
            change="string",
            record_id="string",
            field="string",
            claim_id="string",
            recorded_at="datetime",
        ),
        rows,
    )


# ---------------------------------------------------------------- cells


def _one(value: Any) -> str | None:
    """A text in the first language it has."""
    if isinstance(value, dict):
        return next((str(value[tag]) for tag in LANGUAGES if value.get(tag)), None)
    return None if value is None else str(value)


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False, sort_keys=True)


def _text(value: Any) -> str | None:
    return value if value is None or isinstance(value, str) else _json(value)


def _cell(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime(TIME_FORMAT)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return _json(value)
    return str(value) if isinstance(value, UUID) else value


# ---------------------------------------------------------------- files


def _write(
    folder: Path,
    version: str,
    licence: str,
    tables: list[Table],
    cutoff: datetime,
    previous: dict[str, Any] | None,
    using_hashes: str,
) -> dict[str, Any]:
    (folder / "data").mkdir()
    resources = []
    for table in tables:
        path = folder / "data" / f"{table.name}.csv"
        with path.open("w", encoding="utf-8", newline="") as out:
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow([f["name"] for f in table.fields])
            writer.writerows(table.rows)
        resources.append(
            {
                "name": table.name.replace("_", "-"),
                "title": table.title,
                "path": f"data/{table.name}.csv",
                "profile": "tabular-data-resource",
                "format": "csv",
                "mediatype": "text/csv",
                "encoding": "utf-8",
                "bytes": path.stat().st_size,
                "hash": f"sha256:{_sha256(path)}",
                "rows": len(table.rows),
                "schema": {"fields": table.fields},
            }
        )
    package = {
        "profile": "tabular-data-package",
        "name": NAME,
        "title": "Political Accountability Platform: open data",
        "version": version,
        "created": cutoff.astimezone(UTC).strftime(TIME_FORMAT),
        "as_of": timezone.localdate(cutoff).isoformat(),
        "ledger_cutoff": cutoff.astimezone(UTC).strftime(TIME_FORMAT),
        "schema_version": API_SCHEMA_VERSION,
        "previous_version": previous["version"] if previous else None,
        "chain_head": chain_head(using_hashes),
        "licenses": [{"name": licence, **LICENCES[licence]}],
        "resources": resources,
    }
    sources = next(t for t in tables if t.name == "sources")
    texts = {
        PACKAGE: json.dumps(package, ensure_ascii=False, indent=1),
        README: _readme(version, timezone.localdate(cutoff).isoformat()),
        LICENSE: f"{LICENCES[licence]['title']} ({licence})\n{LICENCES[licence]['path']}\n",
        ATTRIBUTION: _attribution(sources.rows),
    }
    for name, content in texts.items():
        (folder / name).write_text(content.rstrip("\n") + "\n", encoding="utf-8", newline="\n")
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    lines = [f"{_sha256(p)}  {p.relative_to(folder).as_posix()}" for p in files]
    (folder / CHECKSUMS).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return package


def chain_head(using: str) -> str:
    """One hash over the latest hash of every field's chain: a fingerprint of the ledger, so
    whoever can read the ledger can check that its past has not changed since. Needs a login
    that may read the hashes (the public one may not)."""
    digest = hashlib.sha256()
    with connections[using].cursor() as cursor:
        cursor.execute(
            "SELECT DISTINCT ON (state_code, entity_id, field_key) hash FROM claim "
            "ORDER BY state_code, entity_id, field_key, chain_seq DESC"
        )
        for (value,) in cursor.fetchall():
            digest.update(bytes(value))
    return digest.hexdigest()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _attribution(sources: Iterable[list[Any]]) -> str:
    issuers = sorted({row[3] for row in sources if row[3]})
    return "\n".join(
        ["The facts in this release come from documents issued by:", ""]
        + [f"- {name}" for name in issuers]
        + ["", "Each document, with its web address, is in data/sources.csv."]
    )


def _readme(version: str, as_of: str) -> str:
    return f"""Political Accountability Platform: open data, release {version}
The record as it stood on {as_of}.

- datapackage.json describes every table and column (Frictionless Data Package).
- data/claims.csv holds every published value with its source. The other tables hold the
  values shown on that day, one row per record.
- data/changes.csv lists what is new since the release before.
- {CHECKSUMS} lists the SHA-256 of every file.

Money is in paise (100 paise = 1 rupee). A `checked` value was confirmed by a checker.
Statuses and totals are worked out when asked, so they are in the API and not here.
A pending case is not a conviction.
Documents that may only be linked to, readers' ratings, photos and map shapes are left out.
"""
