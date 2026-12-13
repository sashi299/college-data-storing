"""Restore a pilot SQLite backup to a disposable path and verify integrity.

Usage: python scripts/restore_pilot.py backup.db --target /tmp/aitam-restore.db
The script never overwrites the configured live database unless --target is
explicitly supplied; use only on college-approved copies.
"""
import argparse
import hashlib
import shutil
import sqlite3
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("backup", type=Path)
    ap.add_argument("--target", type=Path, required=True)
    args = ap.parse_args()
    if not args.backup.is_file():
        print(f"FAIL backup not found: {args.backup}")
        return 1
    args.target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(args.backup, args.target)
    with sqlite3.connect(args.target) as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    digest = hashlib.sha256(args.target.read_bytes()).hexdigest()
    ok = integrity == "ok" and tables > 0
    print(f"integrity={integrity}; tables={tables}; sha256={digest}")
    print("RESTORE TEST PASSED" if ok else "RESTORE TEST FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
