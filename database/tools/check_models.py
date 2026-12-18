"""Fail if any Django model disagrees with the real database schema.

    python database/tools/check_models.py [--settings config.settings.test]

Checks, for every concrete model (including Django's built-in and auto-created M2M tables):
- the table exists;
- every field's column exists, with matching NULL-ability and a compatible type;
- every model in a `pap.*` app is `managed = False` (the schema lives in database/).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))


@dataclass(frozen=True)
class Column:
    data_type: str
    udt_name: str
    max_length: int | None
    nullable: bool


# Django db_type prefix -> information_schema.data_type
_TYPE_MAP = {
    "varchar": "character varying",
    "char": "character",
    "integer": "integer",
    "bigint": "bigint",
    "smallint": "smallint",
    "boolean": "boolean",
    "text": "text",
    "jsonb": "jsonb",
    "uuid": "uuid",
    "date": "date",
    "time": "time without time zone",
    "timestamp with time zone": "timestamp with time zone",
    "double precision": "double precision",
    "numeric": "numeric",
    "interval": "interval",
    "bytea": "bytea",
    "inet": "inet",
}


def expected_type(db_type: str) -> tuple[str | None, int | None]:
    """('character varying', 150) for 'varchar(150)'; (None, None) if we cannot judge."""
    base = db_type.lower().split(" check ")[0].strip()
    match = re.fullmatch(r"([a-z ]+?)\s*(?:\((\d+)(?:,\s*\d+)?\))?", base)
    if not match:
        return None, None
    name, length = match[1].strip(), match[2]
    mapped = _TYPE_MAP.get(name)
    if mapped is None:
        return None, None
    max_length = int(length) if length and name in {"varchar", "char"} else None
    return mapped, max_length


def load_columns() -> dict[str, dict[str, Column]]:
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT table_name, column_name, data_type, udt_name,
                   character_maximum_length, is_nullable = 'YES'
              FROM information_schema.columns
             WHERE table_schema = current_schema()
            """
        )
        tables: dict[str, dict[str, Column]] = {}
        for table, column, data_type, udt, max_len, nullable in cursor.fetchall():
            tables.setdefault(table, {})[column] = Column(data_type, udt, max_len, nullable)
    return tables


# Installed only because djangorestframework-simplejwt imports their models; their tables
# are never created (tests/test_settings.py checks that they stay absent).
DJANGO_ONLY_APPS = frozenset({"auth", "contenttypes"})


def check() -> list[str]:
    from django.apps import apps
    from django.db import connection

    tables = load_columns()
    problems: list[str] = []

    for model in apps.get_models(include_auto_created=True):
        meta = model._meta
        if meta.proxy or meta.app_label in DJANGO_ONLY_APPS:
            continue
        label = f"{meta.app_label}.{meta.object_name}"
        if model.__module__.startswith("pap.") and meta.managed:
            problems.append(f"{label}: pap models must set managed = False")

        columns = tables.get(meta.db_table)
        if columns is None:
            problems.append(f"{label}: table {meta.db_table!r} does not exist")
            continue

        for field in meta.local_concrete_fields:
            column = columns.get(field.column)
            if column is None:
                problems.append(f"{label}.{field.name}: column {field.column!r} missing")
                continue
            if field.null != column.nullable:
                problems.append(
                    f"{label}.{field.name}: model null={field.null}, "
                    f"database nullable={column.nullable}"
                )
            db_type = field.db_type(connection)
            if db_type is None:
                continue
            want, want_len = expected_type(db_type)
            if want is None:
                continue  # geometry, arrays, etc.: checked by integration tests instead
            if (
                meta.auto_created
                and field.primary_key
                and (want, column.data_type) == ("integer", "bigint")
            ):
                # Django's own migrations create auto M2M ids as bigint (from
                # DEFAULT_AUTO_FIELD) while the runtime model says integer. The DB
                # column is wider, so this is safe; plain `migrate` does the same.
                continue
            if want != column.data_type:
                problems.append(
                    f"{label}.{field.name}: model type {db_type!r}, database {column.data_type!r}"
                )
            elif want_len is not None and want_len != column.max_length:
                problems.append(
                    f"{label}.{field.name}: model length {want_len}, database {column.max_length}"
                )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--settings", default=os.environ.get("DJANGO_SETTINGS_MODULE"))
    args = parser.parse_args(argv)
    os.environ["DJANGO_SETTINGS_MODULE"] = args.settings or "config.settings.dev"

    import django

    django.setup()
    problems = check()
    if problems:
        print(f"check_models: {len(problems)} drift problem(s):", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("check_models: every model matches the database")
    return 0


if __name__ == "__main__":
    sys.exit(main())
