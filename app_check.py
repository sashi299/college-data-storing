"""python -m app_check — green/red environment checklist.

Checks: Python version, pinned deps importable, DB schema tables present,
settings version + confirmed status, gitignore coverage, pilot-mode data
presence (informational). Exit code 0 only if all hard checks pass.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _line(ok, label, detail=""):
    print(f"[{'OK ' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail else ""))
    return ok


def main():
    results = []
    results.append(_line(sys.version_info >= (3, 11), "Python >= 3.11", sys.version.split()[0]))
    for mod in ("streamlit", "pandas", "plotly", "openpyxl", "reportlab", "sklearn"):
        try:
            __import__(mod)
            results.append(_line(True, f"import {mod}"))
        except Exception as e:
            results.append(_line(False, f"import {mod}", str(e)[:80]))

    from src.db import current_mode, get_connection, get_config, resolve_db_path

    mode = current_mode()
    db_path = resolve_db_path()
    results.append(_line(True, f"APP_MODE={mode}", str(db_path)))
    conn = get_connection()
    try:
        tables = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        needed = {"config", "users", "subject_results", "attendance", "question_marks",
                  "co_question_map", "co_po_map", "indirect_scores", "audit_log",
                  "settings_history", "mentor_assignments", "mentor_actions"}
        missing = sorted(needed - tables)
        results.append(_line(not missing, "DB schema tables", f"missing: {missing}" if missing else f"{len(needed)} present"))
        try:
            row = conn.execute("SELECT MAX(version) FROM settings_history").fetchone()
            version = row[0] if row else None
        except Exception:
            version = None
        results.append(_line(version is not None, "settings_history version", f"v{version}" if version else "none"))
        cfg = get_config(conn)
        status = cfg.get("settings_status", "MISSING")
        confirmed = status == "iqac_confirmed"
        results.append(_line(True, "settings confirmed status",
                             "IQAC-CONFIRMED" if confirmed else f"NOT confirmed ({status}) — DEMO DEFAULT label stays"))
        results.append(_line("session_timeout_minutes" in cfg, "session timeout config",
                             cfg.get("session_timeout_minutes", "missing") + " min"))
    finally:
        conn.close()

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8", errors="ignore") if (ROOT / ".gitignore").exists() else ""
    for token in ("data/*.db", "data/pilot_users.json", "data/fixtures/", "data/backups/"):
        results.append(_line(token in gitignore, f".gitignore covers {token}"))

    pilot_db = ROOT / "data" / "pilot.db"
    pilot_users = ROOT / "data" / "pilot_users.json"
    print(f"[INFO] pilot data present: pilot.db={'yes' if pilot_db.exists() else 'no'}, "
          f"pilot_users.json={'yes' if pilot_users.exists() else 'no'} "
          f"(expected in pilot deployments; absent is fine in demo)")

    # Disk space + backup freshness (hard failures only in production).
    import shutil as _shutil
    from datetime import datetime as _dt
    try:
        free_gb = _shutil.disk_usage(ROOT).free / (1024 ** 3)
        results.append(_line(free_gb >= 1.0, "disk space >= 1 GB free", f"{free_gb:.1f} GB free"))
    except Exception as e:
        results.append(_line(False, "disk space check", str(e)[:80]))
    from src.production_guard import is_production as _is_prod
    backups = sorted((ROOT / "data" / "backups").glob("pilot_*.db")) if (ROOT / "data" / "backups").exists() else []
    if backups:
        age_h = (_dt.now() - _dt.fromtimestamp(backups[-1].stat().st_mtime)).total_seconds() / 3600
        results.append(_line(age_h <= 48, "backup freshness <= 48h", f"newest backup {age_h:.1f}h old"))
    elif pilot_db.exists() or _is_prod():
        results.append(_line(False, "backup freshness <= 48h", "no backup in data/backups/"))
    else:
        print("[INFO] no pilot backup expected in demo mode.")

    # Production guard (demo runs stay informational).
    from src.production_guard import check_production, is_production
    if is_production():
        perrors, pwarnings = check_production(ROOT)
        for w in pwarnings:
            print(f"[WARN] {w}")
        results.append(_line(not perrors, "production guard", "; ".join(perrors) if perrors else "passed"))
    else:
        print("[INFO] PRODUCTION not set — production guard skipped (demo/localhost run).")

    version_file = ROOT / "VERSION"
    ver = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else "?"
    print(f"[INFO] app VERSION: {ver}")
    ok = all(results)
    print("RESULT:", "ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED (see above)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
