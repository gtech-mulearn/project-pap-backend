"""Roll back the most recently applied alters using their .rollback.sql files.

    python database/tools/rollback.py [--steps N | --all] [--dbname NAME] [--assert-clean]

Each rollback runs in its own transaction together with removing its schema_history row.
--assert-clean (CI) fails unless the database is back to empty: no tables, views, functions
or extensions left except schema_history and plpgsql.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _common import ToolError, connect, discover_alters, read_sql

LEFTOVER_QUERY = """
SELECT 'relation ' || c.relname
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast')
   AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
   AND c.relname <> 'schema_history'
UNION ALL
SELECT 'function ' || p.proname
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
UNION ALL
SELECT 'extension ' || extname FROM pg_extension WHERE extname <> 'plpgsql'
UNION ALL
SELECT 'schema ' || nspname FROM pg_namespace
 WHERE nspname NOT IN ('public', 'pg_catalog', 'information_schema', 'pg_toast')
   AND nspname NOT LIKE 'pg_temp_%' AND nspname NOT LIKE 'pg_toast_temp_%'
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--dbname")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--steps", type=int, default=1)
    group.add_argument("--all", action="store_true")
    parser.add_argument("--assert-clean", action="store_true")
    args = parser.parse_args(argv)

    try:
        alters = {a.version: a for a in discover_alters()}
        with connect(args.dbname) as conn:
            applied = [
                str(row[0])
                for row in conn.execute(
                    "SELECT version FROM schema_history ORDER BY version DESC"
                ).fetchall()
            ]
        targets = applied if args.all else applied[: args.steps]

        for version in targets:
            alter = alters.get(version)
            if alter is None:
                raise ToolError(f"alter {version} is applied but its files are missing")
            with connect(args.dbname) as conn, conn.transaction():
                conn.execute(read_sql(alter.rollback_path).encode())
                conn.execute("DELETE FROM schema_history WHERE version = %s", (version,))
            print(f"rolled back  {alter.path.name}")

        if args.assert_clean:
            with connect(args.dbname) as conn:
                leftovers = [str(r[0]) for r in conn.execute(LEFTOVER_QUERY).fetchall()]
            if leftovers:
                raise ToolError("rollbacks left objects behind: " + ", ".join(sorted(leftovers)))
            print("clean: every rollback undid its alter")
        return 0
    except ToolError as exc:
        print(f"rollback: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
