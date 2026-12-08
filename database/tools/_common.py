"""Shared helpers for the database/ tools: file discovery, checksums, connections.

The CI tools connect with POSTGRES_* env vars and can select a scratch database with
--dbname. Only check_models.py reads Django settings for the model registry.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

import psycopg

DATABASE_DIR = Path(__file__).resolve().parent.parent
ALTERS_DIR = DATABASE_DIR / "alters"
OBJECTS_DIR = DATABASE_DIR / "objects"

# Re-runnable objects are applied after alters, in this order (views may call functions, etc.).
OBJECT_KINDS = ("functions", "views", "triggers", "rls")

ALTER_RE = re.compile(r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.sql$")

HISTORY_DDL = """
CREATE TABLE IF NOT EXISTS schema_history (
    version     char(4)     PRIMARY KEY,
    name        text        NOT NULL,
    checksum    char(64)    NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT now(),
    applied_by  text        NOT NULL DEFAULT current_user
);
COMMENT ON TABLE schema_history IS
    'One row per applied database/alters file. Updated with the alter in the same transaction.';
"""


class ToolError(Exception):
    """A problem the operator must fix; printed without a traceback."""


@dataclass(frozen=True)
class Alter:
    version: str
    name: str
    path: Path
    rollback_path: Path

    @property
    def checksum(self) -> str:
        return checksum(self.path)


def read_sql(path: Path) -> str:
    """Read a SQL file with line endings normalised, so checksums match on every OS."""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def checksum(path: Path) -> str:
    return hashlib.sha256(read_sql(path).encode("utf-8")).hexdigest()


def discover_alters(alters_dir: Path = ALTERS_DIR) -> list[Alter]:
    """All forward alters in version order. Enforces naming, pairing and numbering rules."""
    alters: list[Alter] = []
    for path in sorted(alters_dir.glob("*.sql")):
        if path.name.endswith(".rollback.sql"):
            forward = path.with_name(path.name.removesuffix(".rollback.sql") + ".sql")
            if not forward.exists():
                raise ToolError(f"{path.name}: rollback without a matching alter")
            continue
        match = ALTER_RE.match(path.name)
        if not match:
            raise ToolError(f"{path.name}: alters must be named NNNN_lower_snake.sql")
        rollback = path.with_name(path.stem + ".rollback.sql")
        if not rollback.exists():
            raise ToolError(f"{path.name}: missing {rollback.name}")
        alters.append(Alter(match["version"], match["name"], path, rollback))

    for expected, alter in enumerate(alters, start=1):
        if int(alter.version) != expected:
            raise ToolError(
                f"{alter.path.name}: expected version {expected:04d}; "
                "alters must be numbered 0001, 0002, ... with no gaps or duplicates"
            )
    return alters


def discover_objects(objects_dir: Path = OBJECTS_DIR) -> list[Path]:
    files: list[Path] = []
    for kind in OBJECT_KINDS:
        files.extend(sorted((objects_dir / kind).glob("*.sql")))
    return files


def conninfo(dbname: str | None = None) -> str:
    params = {
        "host": os.environ.get("POSTGRES_HOST", "localhost"),
        "port": os.environ.get("POSTGRES_PORT", "5432"),
        "dbname": dbname or os.environ.get("POSTGRES_DB", "pap"),
        "user": os.environ.get("POSTGRES_USER", "pap"),
        "password": os.environ.get("POSTGRES_PASSWORD", ""),
        "application_name": "pap-database-tools",
    }
    return psycopg.conninfo.make_conninfo(**{k: v for k, v in params.items() if v})


def connect(
    dbname: str | None = None, autocommit: bool = False
) -> psycopg.Connection[tuple[object, ...]]:
    return psycopg.connect(conninfo(dbname), autocommit=autocommit)


def pg_env(dbname: str | None = None) -> dict[str, str]:
    """Environment for pg_dump/psql subprocesses (libpq PG* variables)."""
    env = dict(os.environ)
    env.update(
        PGHOST=os.environ.get("POSTGRES_HOST", "localhost"),
        PGPORT=os.environ.get("POSTGRES_PORT", "5432"),
        PGDATABASE=dbname or os.environ.get("POSTGRES_DB", "pap"),
        PGUSER=os.environ.get("POSTGRES_USER", "pap"),
        PGPASSWORD=os.environ.get("POSTGRES_PASSWORD", ""),
    )
    return env
