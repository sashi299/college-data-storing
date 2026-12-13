"""SQLite connection + portable schema.

DEMO ONLY: schema uses plain types (TEXT / INTEGER / REAL) with no
SQLite-only constructs, so the same DDL intent can move to
PostgreSQL / Supabase free tier later.
"""
import os
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def current_mode() -> str:
    """APP_MODE=demo|pilot (default demo), read dynamically on each call."""
    mode = os.environ.get("APP_MODE", "demo").strip().lower()
    return mode if mode in ("demo", "pilot") else "demo"


def resolve_db_path(db_path=None):
    if db_path:
        return Path(db_path)
    return ROOT / "data" / ("pilot.db" if current_mode() == "pilot" else "demo.db")


DB_PATH = resolve_db_path()


def quote_identifier(name):
    """Quote an internal SQLite identifier after strict validation."""
    name = str(name)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError("invalid SQL identifier")
    return '"' + name + '"'

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL,
    department_code TEXT NOT NULL DEFAULT 'ALL'
);
CREATE TABLE IF NOT EXISTS departments (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS subject_results (
    id INTEGER PRIMARY KEY,
    demo_roll TEXT NOT NULL,
    department_code TEXT NOT NULL,
    batch TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    semester INTEGER NOT NULL,
    subject_code TEXT NOT NULL,
    subject_name TEXT NOT NULL,
    marks_obtained REAL NOT NULL,
    max_marks REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY,
    demo_roll TEXT NOT NULL,
    department_code TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    semester INTEGER NOT NULL,
    subject_code TEXT NOT NULL,
    attended_sessions INTEGER NOT NULL,
    total_sessions INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS placements (
    id INTEGER PRIMARY KEY,
    demo_roll TEXT NOT NULL,
    department_code TEXT NOT NULL,
    batch TEXT NOT NULL,
    company TEXT,
    stage TEXT NOT NULL,
    package_lpa REAL
);
CREATE TABLE IF NOT EXISTS research_outputs (
    id INTEGER PRIMARY KEY,
    department_code TEXT NOT NULL,
    academic_year TEXT NOT NULL,
    output_type TEXT NOT NULL,
    count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS courses (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    department_code TEXT NOT NULL,
    semester INTEGER NOT NULL,
    academic_year TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS question_marks (
    id INTEGER PRIMARY KEY,
    demo_roll TEXT NOT NULL,
    course_code TEXT NOT NULL,
    assessment TEXT NOT NULL,
    question_id TEXT NOT NULL,
    marks_obtained REAL NOT NULL,
    max_marks REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS co_question_map (
    course_code TEXT NOT NULL,
    assessment TEXT NOT NULL,
    question_id TEXT NOT NULL,
    co_code TEXT NOT NULL,
    PRIMARY KEY (course_code, assessment, question_id)
);
CREATE TABLE IF NOT EXISTS co_po_map (
    course_code TEXT NOT NULL,
    co_code TEXT NOT NULL,
    po_code TEXT NOT NULL,
    weight INTEGER NOT NULL,
    PRIMARY KEY (course_code, co_code, po_code)
);
CREATE TABLE IF NOT EXISTS indirect_scores (
    id INTEGER PRIMARY KEY,
    demo_roll TEXT NOT NULL,
    course_code TEXT NOT NULL,
    co_code TEXT NOT NULL,
    score_percent REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS uploads_audit (
    id INTEGER PRIMARY KEY,
    source_file TEXT NOT NULL,
    dataset TEXT NOT NULL,
    uploaded_by TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    row_count INTEGER NOT NULL,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS time_log (
    id INTEGER PRIMARY KEY,
    task TEXT NOT NULL,
    course_code TEXT,
    user_name TEXT,
    rows_count INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    method TEXT NOT NULL DEFAULT 'app',
    note TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    user_name TEXT,
    action TEXT NOT NULL,
    table_name TEXT,
    detail TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_locks (
    username TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT
);
CREATE TABLE IF NOT EXISTS settings_history (
    id INTEGER PRIMARY KEY,
    version INTEGER NOT NULL,
    settings_json TEXT NOT NULL,
    meta_json TEXT,
    settings_hash TEXT NOT NULL,
    changed_by TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mentor_assignments (
    demo_roll TEXT PRIMARY KEY,
    mentor_username TEXT NOT NULL,
    department_code TEXT NOT NULL DEFAULT 'CSD'
);
CREATE TABLE IF NOT EXISTS mentor_actions (
    id INTEGER PRIMARY KEY,
    demo_roll TEXT NOT NULL,
    mentor_username TEXT NOT NULL,
    action_date TEXT NOT NULL,
    action_type TEXT NOT NULL,
    note TEXT,
    followup_date TEXT,
    outcome_next_sem TEXT,
    created_at TEXT NOT NULL
);
"""


def _ensure_schema(conn):
    """Idempotent: create missing tables + seed missing config keys only.

    This is what makes a fresh pilot DB start EMPTY (schema + config only,
    no synthetic rows) and migrates older demo DBs (e.g. adds time_log and
    new config keys) without overwriting existing/saved values.
    """
    conn.executescript(SCHEMA)
    # Migrations for DBs created before these columns existed.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(time_log)")}
    if "method" not in cols:
        conn.execute("ALTER TABLE time_log ADD COLUMN method TEXT NOT NULL DEFAULT 'app'")
    if "note" not in cols:
        conn.execute("ALTER TABLE time_log ADD COLUMN note TEXT")
    seed_demo_config(conn)
    # Bootstrap settings_history v1 from the demo seed if empty (deterministic).
    if conn.execute("SELECT COUNT(*) FROM settings_history").fetchone()[0] == 0:
        import hashlib
        import json
        from datetime import datetime

        _keys = ("target_percent", "level3_cutoff", "level2_cutoff", "level1_cutoff",
                 "direct_weight", "indirect_weight", "attainment_method",
                 "level_inclusivity", "rounding_mode", "rounding_decimals", "settings_status")
        _snap = {k: str(SEED_DEMO_CONFIG.get(k, "")) for k in _keys}
        _hash = hashlib.sha256(json.dumps(_snap, sort_keys=True).encode("utf-8")).hexdigest()[:8]
        conn.execute(
            "INSERT INTO settings_history (version, settings_json, meta_json, settings_hash, changed_by, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (1, json.dumps(_snap, sort_keys=True), json.dumps({}), _hash, "bootstrap_seed",
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()


def get_connection(db_path=None):
    path = resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    _ensure_schema(conn)
    return conn


def write_audit(conn, user_name, action, table_name=None, detail=None):
    """Append one audit_log row (who, action, timestamp, table) and commit."""
    from datetime import datetime
    conn.execute(
        "INSERT INTO audit_log (user_name, action, table_name, detail, created_at) "
        "VALUES (?,?,?,?,?)",
        (user_name or "unknown", action, table_name, detail,
         datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()


def load_audit_log(conn=None):
    """All audit rows, newest first (shown to IQAC role only in the UI)."""
    import pandas as pd
    close = conn is None
    conn = conn or get_connection()
    try:
        return pd.read_sql_query("SELECT * FROM audit_log ORDER BY id DESC", conn)
    finally:
        if close:
            conn.close()


def _data_tables(conn):
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return [r[0] for r in rows]


def export_all_tables_xlsx_bytes(conn=None):
    """One .xlsx with every table as a sheet (pilot backup export)."""
    import io

    import pandas as pd

    from src.security import sanitize_df

    close = conn is None
    conn = conn or get_connection()
    buf = io.BytesIO()
    try:
        with pd.ExcelWriter(buf, engine="openpyxl") as xl:
            used = set()
            for table in _data_tables(conn):
                df = pd.read_sql_query(f"SELECT * FROM {quote_identifier(table)}", conn)  # nosec B608
                sheet = table[:31]
                base, n = sheet, 1
                while sheet in used:
                    n += 1
                    sheet = f"{base[:28]}_{n}"
                used.add(sheet)
                sanitize_df(df).to_excel(xl, sheet_name=sheet, index=False)
    finally:
        if close:
            conn.close()
    return buf.getvalue()


def clear_all_data_tables(conn):
    """Delete all rows except config + audit_log. Returns cleared table names.

    Used by the pilot 'Delete all pilot data' action; the audit entry for
    the deletion itself is written afterwards and therefore survives.
    """
    cleared = []
    for table in _data_tables(conn):
        if table in ("config", "audit_log"):
            continue
        conn.execute(f"DELETE FROM {quote_identifier(table)}")  # nosec B608
        cleared.append(table)
    conn.commit()
    return cleared


# SINGLE BOOTSTRAP SEED — used ONLY to initialise an empty config table in a
# fresh DEMO database. Runtime code (attainment, UI, tests) must NEVER fall
# back to these values: the config TABLE in the DB is the one source of truth.
# Values here are demo placeholders, explicitly NOT confirmed by IQAC.
SEED_DEMO_CONFIG = {
    "pass_percent": "40",
    "target_percent": "60",
    "level3_cutoff": "70",
    "level2_cutoff": "60",
    "level1_cutoff": "50",
    "direct_weight": "70",
    "indirect_weight": "30",
    "attainment_method": "pct_students_meet_target",
    "level_inclusivity": "ge",
    "rounding_mode": "final_only",
    "rounding_decimals": "2",
    "settings_status": "demo_default",
    "po_rollup_rule": "simple_average",
    "report_institution": "AITAM",
    "report_department": "",
    "report_program": "",
    "report_faculty_name": "",
    "report_regulation": "",
    "backlog_counting_mode": "subject_wise",
    "pass_denominator_mode": "appeared",
    "nirf_recovery_factor": "0.70",
    "graduation_outcomes_weight": "25",
    "session_timeout_minutes": "30",
    "risk_band_low_max": "0.20",
    "risk_band_medium_max": "0.50",
    "risk_min_train_rows": "60",
    "risk_min_class_rows": "10",
}


def seed_demo_config(conn):
    """Insert demo seed config only where keys are missing.
    Existing (possibly IQAC-confirmed / edited) values are never overwritten."""
    conn.executemany(
        "INSERT OR IGNORE INTO config (key, value) VALUES (?, ?)",
        SEED_DEMO_CONFIG.items(),
    )
    conn.commit()


def init_schema(conn=None):
    conn = conn or get_connection()
    conn.executescript(SCHEMA)
    seed_demo_config(conn)
    conn.commit()
    return conn


def get_config(conn=None):
    """Return the raw config dict ({key: str value}) from the DB ONLY.

    No fallback defaults: if the DB/config table is missing a key, it stays
    missing and callers (src/settings.py) raise a clear error instead of
    silently using a hardcoded value.
    """
    close = False
    if conn is None:
        conn = get_connection()
        close = True
    try:
        rows = conn.execute("SELECT key, value FROM config").fetchall()
        return {r["key"]: r["value"] for r in rows}
    except sqlite3.Error:
        return {}
    finally:
        if close:
            conn.close()


def latest_upload_info(dataset, conn=None):
    """Latest source file + date for a dataset, or None. Used by every
    'How was this calculated?' expander and incomplete banners."""
    close = False
    if conn is None:
        conn = get_connection()
        close = True
    try:
        row = conn.execute(
            "SELECT source_file, uploaded_at, row_count, status FROM uploads_audit "
            "WHERE dataset = ? ORDER BY uploaded_at DESC, id DESC LIMIT 1",
            (dataset,),
        ).fetchone()
        return dict(row) if row else None
    except sqlite3.Error:
        return None
    finally:
        if close:
            conn.close()
