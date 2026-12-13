"""Record IQAC-confirmed attainment settings provenance in the pilot DB.

Run ONLY after IQAC has confirmed the values in writing. Prompts for the
source document, confirmer name and the settings values are read from the
existing DB config (review them in the UI first); this script sets
settings_status=iqac_confirmed plus settings_source / confirmed_by / at,
and records a settings_history version. No formulas are changed.
Usage (project root, pilot mode):
    set APP_MODE=pilot && python scripts/confirm_settings_iqac.py
"""
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.db import get_connection, get_config  # noqa: E402
from src.settings import load_attainment_settings, save_attainment_settings, STATUS_IQAC_CONFIRMED  # noqa: E402


def main():
    conn = get_connection()
    try:
        settings = load_attainment_settings(conn)
        cfg = get_config(conn)
        print("Current settings (from DB config):")
        for k in ("target_percent", "level3_cutoff", "level2_cutoff", "level1_cutoff",
                  "direct_weight", "indirect_weight", "attainment_method",
                  "level_inclusivity", "rounding_mode", "rounding_decimals"):
            print(f"  {k} = {settings.get(k)}")
        print(f"  settings_status = {cfg.get('settings_status', '(missing)')}")
        source = input("Source document (e.g. IQAC minutes ref/date): ").strip()
        confirmer = input("Confirmed by (name/role): ").strip()
        if not source or not confirmer:
            print("Source and confirmer are required. Nothing saved.")
            return 1
        when = datetime.now().isoformat(timespec="seconds")
        actor = confirmer
        save_attainment_settings(settings, STATUS_IQAC_CONFIRMED, conn=conn, actor=actor,
                                 meta={"source": source, "confirmed_by": confirmer, "confirmed_at": when})
        conn.execute(
            "INSERT INTO config (key, value) VALUES (?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            [("settings_source", source), ("settings_confirmed_by", confirmer),
             ("settings_confirmed_at", when)])
        conn.commit()
        print(f"Recorded IQAC-confirmed settings (source={source!r}, by={confirmer!r}, at={when}).")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
