"""Apply pending alters in order, then re-run every file in objects/.

    python database/tools/apply.py [--dbname NAME] [--create-db] [--dry-run]

- Each alter runs in its own transaction together with its schema_history row,
  so a failed alter leaves nothing behind.
- Refuses to run if an applied alter's file has changed or disappeared
  (fix mistakes with a NEW alter, never by editing an applied one).
- objects/ files are CREATE OR REPLACE definitions; they are re-applied every run.
- Alters must be plain SQL (no psql meta-commands such as \\i or \\copy).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import (
    HISTORY_DDL,
    Alter,
    ToolError,
    connect,
    discover_alters,
    discover_objects,
    read_sql,
)


def ensure_database(dbname: str) -> None:
    """Create the database from template0 if it does not exist (dev and CI only)."""
    with connect("postgres", autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (dbname,)).fetchone()
        if not exists:
            conn.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8'").format(
                    sql.Identifier(dbname)
                )
            )
            print(f"created database {dbname}")


def applied_versions(dbname: str | None) -> dict[str, str]:
    with connect(dbname) as conn:
        conn.execute(HISTORY_DDL)
        rows = conn.execute("SELECT version, checksum FROM schema_history").fetchall()
    return {str(version): str(chk) for version, chk in rows}


def verify_history(alters: list[Alter], applied: dict[str, str]) -> list[Alter]:
    """Return the pending alters; raise if history and files disagree."""
    by_version = {a.version: a for a in alters}
    for version, recorded in sorted(applied.items()):
        alter = by_version.get(version)
        if alter is None:
            raise ToolError(f"alter {version} is recorded as applied but its file is missing")
        if alter.checksum != recorded:
            raise ToolError(
                f"{alter.path.name} changed after it was applied "
                f"(recorded {recorded[:12]}, file {alter.checksum[:12]}). "
                "Never edit an applied alter: write a new one."
            )
    pending = [a for a in alters if a.version not in applied]
    if applied and pending and min(a.version for a in pending) < max(applied):
        raise ToolError("an older alter is pending after newer ones were applied")
    return pending


def apply_alter(dbname: str | None, alter: Alter) -> None:
    with connect(dbname) as conn, conn.transaction():
        conn.execute(read_sql(alter.path).encode())
        conn.execute(
            "INSERT INTO schema_history (version, name, checksum) VALUES (%s, %s, %s)",
            (alter.version, alter.name, alter.checksum),
        )


def apply_objects(dbname: str | None, files: list[Path]) -> None:
    if not files:
        return
    with connect(dbname) as conn, conn.transaction():
        for path in files:
            conn.execute(read_sql(path).encode())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--dbname", help="database to apply to (default: $POSTGRES_DB)")
    parser.add_argument("--create-db", action="store_true", help="create the database if missing")
    parser.add_argument("--dry-run", action="store_true", help="list pending alters only")
    args = parser.parse_args(argv)

    try:
        if args.create_db:
            import os

            ensure_database(args.dbname or os.environ.get("POSTGRES_DB", "pap"))
        alters = discover_alters()
        pending = verify_history(alters, applied_versions(args.dbname))
        objects = discover_objects()

        if args.dry_run:
            for alter in pending:
                print(f"pending  {alter.path.name}")
            print(f"{len(pending)} pending alter(s), {len(objects)} object file(s)")
            return 0

        for alter in pending:
            apply_alter(args.dbname, alter)
            print(f"applied  {alter.path.name}")
        apply_objects(args.dbname, objects)
        print(f"done: {len(pending)} alter(s) applied, {len(objects)} object file(s) refreshed")
        return 0
    except ToolError as exc:
        print(f"apply: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
