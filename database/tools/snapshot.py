"""Regenerate (or check) database/dev.sql and database/prod.sql.

    python database/tools/snapshot.py [--dbname NAME]           # write both snapshots
    python database/tools/snapshot.py [--dbname NAME] --check   # exit 1 if files are stale

The snapshot is `pg_dump --schema-only` of a database built from the alters, normalised so
it is byte-stable, plus the schema_history rows (without timestamps) so a database built from
a snapshot knows which alters it already contains.

The snapshots contain plain SQL for the PostgreSQL GUI. In disposable CI databases:
    psql -X -1 -v ON_ERROR_STOP=1 -f database/dev.sql

Set PAP_PG_DUMP to change the pg_dump command, e.g.
    PAP_PG_DUMP="docker compose exec -T db pg_dump"
pg_dump must be version 16 (newer versions emit settings PostgreSQL 16 rejects).
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import DATABASE_DIR, ToolError, connect, pg_env

ENVIRONMENTS = ("dev", "prod")

# Lines that vary between runs or pg_dump builds and carry no schema meaning.
_NOISE = re.compile(r"^(\\restrict |\\unrestrict |-- Dumped (from|by) )")


def normalise(dump: str) -> str:
    lines = [line for line in dump.replace("\r\n", "\n").split("\n") if not _NOISE.match(line)]
    text = "\n".join(lines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def pg_dump_schema(dbname: str | None) -> str:
    command = shlex.split(os.environ.get("PAP_PG_DUMP", "pg_dump"))
    # Owners are environment-specific (database/roles/, P5). Grants are kept only for the
    # zone logins (see keep_public_read_grants): the snapshot records alters
    # 0011, 0012, 0025 and 0027 as applied, so a database built from it must already
    # have what they granted.
    command += ["--schema-only", "--no-owner"]
    if dbname:
        command += ["--dbname", dbname]
    try:
        result = subprocess.run(
            command, env=pg_env(dbname), capture_output=True, text=True, check=False
        )
    except FileNotFoundError as exc:
        raise ToolError(f"pg_dump not found ({exc}); set PAP_PG_DUMP") from exc
    if result.returncode != 0:
        raise ToolError(f"pg_dump failed: {result.stderr.strip()}")
    version_line = next((ln for ln in result.stdout.splitlines() if "Dumped by pg_dump" in ln), "")
    if version_line and "version 16." not in version_line:
        raise ToolError(f"pg_dump must be version 16, got: {version_line.strip()}")
    return keep_public_read_grants(result.stdout)


# Logins of the zones that touch the tables: the public read login and the reader login
# (ratings and messages; it replaced report_intake in alter 0025, which keeps no access).
# Each is created without login here (the database manager adds a password on hosted
# databases); alters 0011, 0012, 0025 and 0027 grant them access.
GRANTED_ROLES = ("pap_read", "report_intake", "reader_intake", "staff_edit")


def _create_roles() -> str:
    parts = ["--", "-- Logins of the database zones (grants follow each object below).", "--", ""]
    for role in GRANTED_ROLES:
        parts += [
            "DO $$",
            "BEGIN",
            f"    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN",
            f"        CREATE ROLE {role} NOLOGIN;",
            "    END IF;",
            "END",
            "$$;",
            "",
        ]
    return chr(10).join(parts) + chr(10)


def keep_public_read_grants(dump: str) -> str:
    """Drop every GRANT/REVOKE/default-privilege line except the grants to the zone logins.

    pg_dump writes each privilege statement on one line. The ones for owners and other
    roles depend on the environment and are dropped; the ones for GRANTED_ROLES
    are kept, with the statements that create those roles put first.
    """
    kept: list[str] = []
    for line in dump.split(chr(10)):
        if line.startswith(("GRANT ", "REVOKE ", "ALTER DEFAULT PRIVILEGES")):
            if line.startswith("GRANT ") and re.search(rf" TO ({'|'.join(GRANTED_ROLES)});$", line):
                kept.append(line)
            continue
        kept.append(line)
    text = chr(10).join(kept)
    marker = "SET statement_timeout"
    index = text.find(marker)
    if index < 0:
        raise ToolError("pg_dump output has no SET statement_timeout line to anchor the role")
    return text[:index] + _create_roles() + text[index:]


def history_inserts(dbname: str | None) -> str:
    with connect(dbname) as conn:
        rows = conn.execute(
            "SELECT version, name, checksum FROM schema_history ORDER BY version"
        ).fetchall()
    lines = [
        "--",
        "-- Applied alters (so apply.py treats a snapshot-built DB as up to date)",
        "--",
        "",
    ]
    for version, name, chk in rows:
        lines.append(
            "INSERT INTO public.schema_history (version, name, checksum) "
            f"VALUES ('{version}', '{name}', '{chk}');"
        )
    return "\n".join(lines) + "\n"


def render(environment: str, schema: str, history: str) -> str:
    header = (
        f"-- PAP full schema snapshot: {environment}\n"
        "-- GENERATED by database/tools/snapshot.py. Do not edit by hand.\n"
        "-- Change the schema with a new file in database/alters/, then regenerate.\n\n"
    )
    return header + schema + "\n" + history


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--dbname")
    parser.add_argument("--check", action="store_true", help="fail if snapshots are stale")
    args = parser.parse_args(argv)

    try:
        schema = normalise(pg_dump_schema(args.dbname))
        history = history_inserts(args.dbname)
        stale: list[str] = []
        for environment in ENVIRONMENTS:
            # Environments differ only once roles/grants land (P5); kept separate from day one.
            content = render(environment, schema, history)
            path = DATABASE_DIR / f"{environment}.sql"
            current = (
                path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.exists() else ""
            )
            if args.check:
                if current != content:
                    stale.append(path.name)
            elif current != content:
                path.write_text(content, encoding="utf-8", newline="\n")
                print(f"wrote {path.relative_to(DATABASE_DIR.parent)}")
        if stale:
            raise ToolError(
                "snapshots do not match the database: "
                + ", ".join(stale)
                + ". Run database/tools/snapshot.py and commit the result."
            )
        if args.check:
            print("snapshots match the database")
        return 0
    except ToolError as exc:
        print(f"snapshot: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
