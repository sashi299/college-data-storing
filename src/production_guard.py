"""Production startup guard (LAN pilot only). No calculation logic here.

Production is opt-in: PRODUCTION=1. When enabled the app refuses to start if
  * APP_MODE is demo while pilot data files are present (wrong-mode risk),
  * any seeded demo account/credential shape is present,
  * settings lack provenance (source + IQAC confirmer + date), or
  * Streamlit would be exposed without the HTTPS reverse proxy
    (localhost binding only earns a warning).
Returns (errors, warnings): plain strings, no personal data.
"""
import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

# Seeded demo usernames must never exist on a production install.
DEMO_USERNAMES = {"iqac", "hod_csd", "examcell", "tpo", "mentor1", "mentor2"}
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def is_production(env=None):
    env = os.environ if env is None else env
    return str(env.get("PRODUCTION", "")).strip().lower() in ("1", "true", "yes", "on")


def _mode(env):
    m = str(env.get("APP_MODE", "demo") or "demo").strip().lower()
    return m if m in ("demo", "pilot") else "demo"


def check_production(root, env=None, bind_address="127.0.0.1"):
    """Return (errors, warnings) for a production install rooted at `root`."""
    env = os.environ if env is None else env
    root = Path(root)
    data = root / "data"
    errors, warnings = [], []

    pilot_db = data / "pilot.db"
    pilot_users = data / "pilot_users.json"
    demo_db = data / "demo.db"

    if _mode(env) != "pilot" and (pilot_db.exists() or pilot_users.exists()):
        errors.append("APP_MODE is demo but pilot data is present — refusing "
                      "(set APP_MODE=pilot for production, never mix modes).")
    if _mode(env) == "pilot" and not pilot_db.exists():
        errors.append("pilot database data/pilot.db is missing.")
    if _mode(env) == "pilot" and not pilot_users.exists():
        errors.append("pilot users data/pilot_users.json is missing "
                      "(create users with scripts/create_pilot_user.py).")

    # Demo credentials: seeded demo usernames, or non-PBKDF2 pilot records.
    if pilot_users.exists():
        try:
            users = json.loads(pilot_users.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            users = {}
            errors.append("data/pilot_users.json is unreadable/corrupt.")
        for name, rec in (users or {}).items():
            if str(name).strip().lower() in DEMO_USERNAMES:
                errors.append(f"demo username present in pilot users: {name} — use real per-person usernames.")
            if not isinstance(rec, dict) or not rec.get("salt") or not rec.get("hash") \
                    or int(rec.get("iterations", 0) or 0) < 210_000:
                errors.append(f"pilot user '{name}' is not PBKDF2 (salt/hash/iterations>=210000 required).")

    # Demo DB users copied into the pilot DB (unsalted SHA-256 demo shape).
    for candidate in (pilot_db, demo_db) if _mode(env) == "pilot" else ():
        if not candidate.exists():
            continue
        try:
            conn = sqlite3.connect(candidate)
            try:
                rows = conn.execute(
                    "SELECT username, password_hash FROM users").fetchall()
            finally:
                conn.close()
        except sqlite3.Error:
            continue
        for uname, phash in rows:
            if str(uname).strip().lower() in DEMO_USERNAMES and _SHA256_RE.match(str(phash or "")):
                errors.append(f"demo credential found in {candidate.name} for user '{uname}'.")
                break

    # Settings provenance: must be IQAC-confirmed with source/by/at recorded.
    db_for_settings = pilot_db if _mode(env) == "pilot" else demo_db
    if db_for_settings.exists():
        try:
            conn = sqlite3.connect(db_for_settings)
            try:
                cfg = dict(conn.execute("SELECT key, value FROM config").fetchall())
            finally:
                conn.close()
        except sqlite3.Error:
            cfg = {}
        if cfg.get("settings_status") != "iqac_confirmed":
            errors.append("settings are not IQAC-confirmed (config settings_status).")
        for key in ("settings_source", "settings_confirmed_by", "settings_confirmed_at"):
            if not str(cfg.get(key, "")).strip():
                errors.append(f"settings provenance missing: config '{key}' is empty.")
        when = str(cfg.get("settings_confirmed_at", "")).strip()
        if when:
            try:
                datetime.fromisoformat(when)
            except ValueError:
                errors.append("settings_confirmed_at is not an ISO date/time.")

    # HTTPS proxy: required unless Streamlit stays on localhost (warn only).
    behind_proxy = str(env.get("AITAM_BEHIND_HTTPS_PROXY", "")).strip().lower() in ("1", "true", "yes", "on")
    if not behind_proxy:
        msg = "HTTPS reverse proxy not detected (set AITAM_BEHIND_HTTPS_PROXY=1 behind Caddy)."
        if str(bind_address).strip() in ("127.0.0.1", "localhost", "::1"):
            warnings.append(msg + " Streamlit bound to localhost only — warning only.")
        else:
            errors.append(msg + f" Refusing non-localhost bind {bind_address} without HTTPS proxy.")
    return errors, warnings


def enforce_production(root, env=None, bind_address="127.0.0.1"):
    """Raise RuntimeError listing all production errors (warnings returned)."""
    errors, warnings = check_production(root, env=env, bind_address=bind_address)
    if errors:
        raise RuntimeError("PRODUCTION REFUSED: " + " ".join(errors))
    return warnings
