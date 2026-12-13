"""Attainment settings — ONE source of truth: the `config` table in the DB.

All consumers (generator-seeded DB, Streamlit UI, tests) go through here:
  - load_attainment_settings()  reads + types + validates DB config
  - save_attainment_settings()  writes validated settings back to the DB

There are deliberately NO hardcoded fallback defaults in this module (or in
src/attainment.py / the UI): a missing key is an error, never a guess.
The only place demo seed values exist is src/db.py SEED_DEMO_CONFIG, used
solely to initialise a fresh demo DB; status there is "demo_default".
"""
from src.db import get_connection, get_config, write_audit

ATTAINMENT_KEYS = [
    "target_percent",
    "level3_cutoff",
    "level2_cutoff",
    "level1_cutoff",
    "direct_weight",
    "indirect_weight",
    "attainment_method",
    "level_inclusivity",
    "rounding_mode",
    "rounding_decimals",
]
ALLOWED_INCLUSIVITY = ("ge", "gt")
SETTINGS_STATUS_KEY = "settings_status"
STATUS_DEMO_DEFAULT = "demo_default"
STATUS_EDITED_IN_DEMO = "edited_in_demo"
STATUS_IQAC_CONFIRMED = "iqac_confirmed"
ALLOWED_METHODS = ("pct_students_meet_target", "class_average")
ALLOWED_ROUNDING_MODES = ("final_only", "every_stage")

_FLOAT_KEYS = ("target_percent", "level3_cutoff", "level2_cutoff",
               "level1_cutoff", "direct_weight", "indirect_weight")


def validate_attainment_settings(settings: dict):
    """Return a list of validation errors ([] = valid). No defaults assumed."""
    errors = []
    if not isinstance(settings, dict):
        return ["settings must be a dict loaded from the DB config table"]
    missing = [k for k in ATTAINMENT_KEYS if k not in settings]
    if missing:
        errors.append(
            "Missing attainment setting(s) in DB config table: "
            + ", ".join(missing)
            + " — run scripts/generate_demo_data.py or fix the config table (no fallback exists).")
        return errors
    for k in _FLOAT_KEYS:
        try:
            v = float(settings[k])
            if not (0.0 <= v <= 100.0):
                errors.append(f"{k} must be between 0 and 100 (got {v}).")
        except (TypeError, ValueError):
            errors.append(f"{k} must be numeric (got {settings[k]!r}).")
    if not errors:
        if not (float(settings["level3_cutoff"]) > float(settings["level2_cutoff"])
                > float(settings["level1_cutoff"])):
            errors.append("Level cutoffs must satisfy level3 > level2 > level1.")
        if float(settings["direct_weight"]) + float(settings["indirect_weight"]) <= 0:
            errors.append("direct_weight + indirect_weight must be > 0.")
    if settings.get("level_inclusivity", "ge") not in ALLOWED_INCLUSIVITY:
        errors.append(f"level_inclusivity must be one of {ALLOWED_INCLUSIVITY} "
                      f"(got {settings.get('level_inclusivity')!r}). "
                      "ge = '>=' (cutoff value counts), gt = '>' (must exceed cutoff).")
    if settings["attainment_method"] not in ALLOWED_METHODS:
        errors.append(f"attainment_method must be one of {ALLOWED_METHODS} "
                      f"(got {settings['attainment_method']!r}).")
    if settings["rounding_mode"] not in ALLOWED_ROUNDING_MODES:
        errors.append(f"rounding_mode must be one of {ALLOWED_ROUNDING_MODES} "
                      f"(got {settings['rounding_mode']!r}). "
                      "final_only = round only at final display; "
                      "every_stage = round direct/indirect/combined before the next step.")
    try:
        dec = int(float(settings["rounding_decimals"]))
        if not (0 <= dec <= 6):
            errors.append("rounding_decimals must be an integer 0..6.")
    except (TypeError, ValueError):
        errors.append(f"rounding_decimals must be numeric (got {settings['rounding_decimals']!r}).")
    return errors


def load_attainment_settings(conn=None, db_path=None):
    """Load typed attainment settings from the DB config table (sole source).

    Raises ValueError with a clear message if the DB/config is missing keys.
    """
    close = False
    if conn is None:
        conn = get_connection(db_path)
        close = True
    try:
        raw = get_config(conn)
    finally:
        if close:
            conn.close()
    settings = {}
    for k in _FLOAT_KEYS:
        if k in raw:
            try:
                settings[k] = float(raw[k])
            except (TypeError, ValueError):
                settings[k] = raw[k]  # let validation report it
    for k in ("attainment_method", "rounding_mode", "level_inclusivity"):
        if k in raw:
            settings[k] = raw[k]
    if "rounding_decimals" in raw:
        try:
            settings["rounding_decimals"] = int(float(raw["rounding_decimals"]))
        except (TypeError, ValueError):
            settings["rounding_decimals"] = raw["rounding_decimals"]
    settings[SETTINGS_STATUS_KEY] = raw.get(SETTINGS_STATUS_KEY, STATUS_DEMO_DEFAULT)
    errors = validate_attainment_settings(settings)
    if errors:
        raise ValueError("Invalid/missing attainment settings in DB config table: "
                         + " ".join(errors))
    return settings


def _snapshot(settings: dict, status: str) -> dict:
    snap = {k: str(settings.get(k, "")) for k in ATTAINMENT_KEYS}
    snap[SETTINGS_STATUS_KEY] = str(status)
    return snap


def _snapshot_hash(snap: dict) -> str:
    import hashlib
    import json
    return hashlib.sha256(json.dumps(snap, sort_keys=True).encode("utf-8")).hexdigest()[:8]


def record_settings_version(conn, settings: dict, status: str, actor=None, meta=None):
    """Append a versioned snapshot to settings_history. Returns {version, hash}."""
    import json
    from datetime import datetime

    snap = _snapshot(settings, status)
    snap_hash = _snapshot_hash(snap)
    row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM settings_history").fetchone()
    version = int(row[0]) + 1
    conn.execute(
        "INSERT INTO settings_history (version, settings_json, meta_json, settings_hash, changed_by, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (version, json.dumps(snap, sort_keys=True), json.dumps(meta or {}, default=str),
         snap_hash, actor or "unknown", datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    return {"version": version, "hash": snap_hash, "snapshot": snap}


def get_settings_version(conn=None, db_path=None):
    """Latest settings version + short hash (printed in every export footer)."""
    close = False
    if conn is None:
        conn = get_connection(db_path)
        close = True
    try:
        row = conn.execute(
            "SELECT version, settings_hash, changed_by, created_at FROM settings_history "
            "ORDER BY version DESC LIMIT 1").fetchone()
    finally:
        if close:
            conn.close()
    if row is None:
        return {"version": 0, "hash": "unrecorded", "changed_by": None, "created_at": None}
    return {"version": int(row[0]), "hash": row[1], "changed_by": row[2], "created_at": row[3]}


def save_attainment_settings(settings: dict, status: str, conn=None, db_path=None, actor=None, meta=None):
    """Validate then persist attainment settings to the config table.

    `status` records provenance: demo_default / edited_in_demo / iqac_confirmed.
    Saving in the UI does NOT by itself confirm anything — callers pass
    iqac_confirmed only when IQAC has actually confirmed the values.
    """
    if status not in (STATUS_DEMO_DEFAULT, STATUS_EDITED_IN_DEMO, STATUS_IQAC_CONFIRMED):
        raise ValueError(f"Unknown settings status: {status!r}")
    errors = validate_attainment_settings(settings)
    if errors:
        raise ValueError("Refusing to save invalid attainment settings: " + " ".join(errors))
    close = False
    if conn is None:
        conn = get_connection(db_path)
        close = True
    try:
        rows = [(k, str(settings[k])) for k in ATTAINMENT_KEYS]
        rows.append((SETTINGS_STATUS_KEY, status))
        conn.executemany(
            "INSERT INTO config (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            rows,
        )
        conn.commit()
        write_audit(conn, actor or "unknown", "update_attainment_settings", "config", status)
        record_settings_version(conn, settings, status, actor=actor, meta=meta)
    finally:
        if close:
            conn.close()
    return load_attainment_settings(db_path=db_path) if close else load_attainment_settings(conn)


BACKLOG_COUNTING_MODES = ("subject_wise", "student_wise")
PASS_DENOMINATOR_MODES = ("appeared", "enrolled")


def save_definitions(values: dict, actor=None, conn=None, db_path=None):
    """Persist selectable backlog/pass definitions (validated, audit-logged)."""
    if "backlog_counting_mode" in values and values["backlog_counting_mode"] not in BACKLOG_COUNTING_MODES:
        raise ValueError(f"backlog_counting_mode must be one of {BACKLOG_COUNTING_MODES}.")
    if "pass_denominator_mode" in values and values["pass_denominator_mode"] not in PASS_DENOMINATOR_MODES:
        raise ValueError(f"pass_denominator_mode must be one of {PASS_DENOMINATOR_MODES}.")
    allowed = {k: v for k, v in values.items()
               if k in ("backlog_counting_mode", "pass_denominator_mode")}
    if not allowed:
        raise ValueError("No recognised definition keys to save.")
    return set_config_values(allowed, actor=actor, conn=conn, db_path=db_path)


def set_config_values(values: dict, actor=None, conn=None, db_path=None):
    """Persist arbitrary config keys (audit-logged). Values stored as text."""
    close = False
    if conn is None:
        conn = get_connection(db_path)
        close = True
    try:
        conn.executemany(
            "INSERT INTO config (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            [(str(k), str(v)) for k, v in values.items()],
        )
        conn.commit()
        write_audit(conn, actor or "unknown", "update_config", "config",
                    ", ".join(sorted(values.keys())))
    finally:
        if close:
            conn.close()
    return get_config(db_path) if close else get_config(conn)


def save_report_template(values: dict, actor=None, conn=None, db_path=None):
    """Persist the report title-block fields (src/report_config.py keys)."""
    from src.report_config import REPORT_SETTING_KEYS
    vals = {k: str(values.get(k, "") or "") for k in REPORT_SETTING_KEYS}
    return set_config_values(vals, actor=actor, conn=conn, db_path=db_path)


def settings_status_label(settings: dict) -> str:
    """Exact banner wording used by the UI until IQAC confirms."""
    if settings.get(SETTINGS_STATUS_KEY) == STATUS_IQAC_CONFIRMED:
        return "Settings marked IQAC-confirmed in DB config (record who confirmed + date in docs/definitions-to-lock.md)."
    return "DEMO DEFAULT - not confirmed by IQAC"
