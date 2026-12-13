"""UNTESTED optional migration helper: SQLite -> PostgreSQL.

Status: UNTESTED against a live PostgreSQL server (no server available in
the pilot environment). Requires the optional dependency:
    pip install psycopg2-binary
Usage:
    set DATABASE_URL=postgresql://user:pass@host:5432/dbname
    python scripts/export_to_postgres.py [--source data/pilot.db]
It creates tables with portable types and copies rows table-by-table.
Verify row counts + reconcile totals before trusting it (docs/deployment.md).
"""
import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PORTABLE_TYPES = {"TEXT": "TEXT", "INTEGER": "INTEGER", "REAL": "DOUBLE PRECISION"}


def quote_identifier(name):
    """Allow only SQLite/PostgreSQL identifiers from sqlite_master metadata."""
    name = str(name)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"invalid SQL identifier: {name!r}")
    return '"' + name + '"'


def main():
    ap = argparse.ArgumentParser(description="UNTESTED SQLite->PostgreSQL export")
    ap.add_argument("--source", default=str(ROOT / "data" / "pilot.db"))
    args = ap.parse_args()
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        print("FAIL set DATABASE_URL first (never hardcode credentials). (incomplete)")
        return 1
    try:
        import psycopg2
    except ImportError:
        print("FAIL optional dependency missing: pip install psycopg2-binary (incomplete)")
        return 1
    src = sqlite3.connect(args.source)
    src.row_factory = sqlite3.Row
    dst = psycopg2.connect(url)
    cur = dst.cursor()
    tables = [r[0] for r in src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
    for table in tables:
        qtable = quote_identifier(table)
        cols = src.execute(f'PRAGMA table_info("{table}")').fetchall()
        coldefs = ", ".join(f'{quote_identifier(c[1])} {PORTABLE_TYPES.get(str(c[2]).upper(), "TEXT")}' for c in cols)
        cur.execute(f'CREATE TABLE IF NOT EXISTS {qtable} ({coldefs})')
        rows = src.execute(f'SELECT * FROM {qtable}').fetchall()  # nosec B608
        if rows:
            names = [c[1] for c in cols]
            placeholders = ",".join(["%s"] * len(names))
            cur.executemany(
                f'INSERT INTO {qtable} ({",".join(quote_identifier(n) for n in names)}) VALUES ({placeholders})',  # nosec B608
                [tuple(r) for r in rows])
        print(f"copied {table}: {len(rows)} row(s)")
    dst.commit()
    print("DONE (UNTESTED helper — verify counts and reconcile before use).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
