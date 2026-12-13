"""Timestamped pilot backup: copies data/pilot.db to data/backups/ and
exports all tables to an .xlsx beside it. Safe to schedule.

Windows Task Scheduler (weekly):
  schtasks /create /tn "AITAM Pilot Backup" /tr "python scripts\\backup_pilot.py" /sc weekly /d MON /st 18:00
Run from the project root. Backups contain REAL data — keep them only on
college-approved storage (see docs/deployment.md).
"""
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    src = ROOT / "data" / "pilot.db"
    if not src.exists():
        print(f"FAIL pilot DB not found: {src} (nothing to back up)")
        return 1
    from src.db import export_all_tables_xlsx_bytes, get_connection

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest_dir = ROOT / "data" / "backups"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_db = dest_dir / f"pilot_{stamp}.db"
    shutil.copy2(src, dest_db)
    conn = get_connection(src)
    try:
        xlsx = dest_dir / f"pilot_tables_{stamp}.xlsx"
        xlsx.write_bytes(export_all_tables_xlsx_bytes(conn))
    finally:
        conn.close()
    print(f"OK backup: {dest_db}")
    print(f"OK backup: {xlsx}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
