"""Login + roles.

Demo mode: users in DB `users` table (trivial SHA-256 — demo only).
Pilot mode (APP_MODE=pilot): users come ONLY from local
data/pilot_users.json (gitignored), created by
scripts/create_pilot_user.py with salted PBKDF2-HMAC-SHA256 (210k rounds).
No pilot passwords exist in code or README.

Roles: director_iqac (aggregates) · hod (own dept) · exam_cell · tpo.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path

from src.db import ROOT, current_mode

PBKDF2_ITERATIONS = 210_000


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def hash_pbkdf2(password: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()


def pilot_users_path() -> Path:
    return ROOT / "data" / "pilot_users.json"


def save_pilot_user(path, username: str, password: str, role: str, department_code: str,
                    must_change_password: bool = True):
    """Create/update one pilot user in the JSON file. Returns public record."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            data = {}
    salt = os.urandom(16)
    data[username.strip()] = {
        "salt": salt.hex(),
        "hash": hash_pbkdf2(password, salt, PBKDF2_ITERATIONS),
        "iterations": PBKDF2_ITERATIONS,
        "role": role,
        "department_code": department_code,
        "must_change_password": bool(must_change_password),
    }
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return {"username": username.strip(), "role": role, "department_code": department_code,
            "must_change_password": bool(must_change_password)}


def verify_pilot_user(data: dict, username: str, password: str):
    rec = (data or {}).get(username.strip())
    if not rec:
        return None
    try:
        computed = hash_pbkdf2(password, bytes.fromhex(rec["salt"]), int(rec["iterations"]))
    except (KeyError, ValueError, TypeError):
        return None
    if not hmac.compare_digest(computed, rec.get("hash", "")):
        return None
    return {"username": username.strip(), "role": rec.get("role", "hod"),
            "department_code": rec.get("department_code", "ALL"),
            "must_change_password": bool(rec.get("must_change_password", False))}


MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 5


def _ensure_lock_table(conn):
    conn.execute(
        "CREATE TABLE IF NOT EXISTS login_locks (username TEXT PRIMARY KEY, "
        "failures INTEGER NOT NULL DEFAULT 0, locked_until TEXT)")


def is_locked(conn, username, now=None):
    """True if this user is currently locked out (5 fails -> 5 minutes)."""
    from datetime import datetime
    if conn is None or not username:
        return False
    _ensure_lock_table(conn)
    row = conn.execute("SELECT locked_until FROM login_locks WHERE username=?",
                       (username.strip(),)).fetchone()
    if row is None or not row["locked_until"]:
        return False
    try:
        until = datetime.fromisoformat(str(row["locked_until"]))
    except ValueError:
        return False
    return until > (now or datetime.now())


def _record_failure(conn, username):
    from datetime import datetime, timedelta
    _ensure_lock_table(conn)
    uname = username.strip()
    row = conn.execute("SELECT failures FROM login_locks WHERE username=?", (uname,)).fetchone()
    failures = (int(row["failures"]) + 1) if row else 1
    locked_until = None
    if failures >= MAX_FAILED_ATTEMPTS:
        locked_until = (datetime.now() + timedelta(minutes=LOCK_MINUTES)).isoformat(timespec="seconds")
        failures = 0
    conn.execute(
        "INSERT INTO login_locks (username, failures, locked_until) VALUES (?,?,?) "
        "ON CONFLICT(username) DO UPDATE SET failures=excluded.failures, "
        "locked_until=excluded.locked_until",
        (uname, failures, locked_until))
    conn.commit()


def _record_success(conn, username):
    _ensure_lock_table(conn)
    conn.execute("DELETE FROM login_locks WHERE username=?", (username.strip(),))
    conn.commit()


def _authenticate_once(conn, username: str, password: str):
    if current_mode() == "pilot":
        path = pilot_users_path()
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return None
        return verify_pilot_user(data, username, password)
    if conn is None:
        return None
    row = conn.execute(
        "SELECT id, username, password_hash, role, department_code "
        "FROM users WHERE username = ?",
        (username.strip(),),
    ).fetchone()
    if row is None or row["password_hash"] != hash_password(password):
        return None
    return dict(row)


def authenticate(conn, username: str, password: str):
    """Authenticate with lockout: 5 failed attempts lock the user 5 minutes."""
    uname = (username or "").strip()
    if conn is not None and uname and is_locked(conn, uname):
        return None
    user = _authenticate_once(conn, uname, password)
    if conn is not None and uname:
        try:
            if user:
                _record_success(conn, uname)
            else:
                _record_failure(conn, uname)
        except Exception:
            pass  # lockout bookkeeping must never crash login itself
    return user


ROLE_VIEWS = {
    "director_iqac": ["backlogs", "pass", "placements", "research", "whatif", "attainment", "reconcile", "dept_overview", "faculty_wizard", "risk", "change_password"],
    "hod": ["backlogs", "pass", "placements", "research", "whatif", "attainment", "reconcile", "dept_overview", "faculty_wizard", "risk", "data_entry", "change_password"],
    "exam_cell": ["backlogs", "pass", "attainment", "reconcile", "faculty_wizard", "data_entry", "change_password"],
    "mentor": ["risk", "change_password"],
    "tpo": ["placements", "change_password"],
}


def can_access(role: str, view_key: str) -> bool:
    return view_key in ROLE_VIEWS.get(role, [])


def allowed_departments(user: dict, all_codes):
    if user.get("role") == "hod":
        return [user.get("department_code", "CSD")]
    return list(all_codes)


def is_aggregate_only(user: dict) -> bool:
    return user.get("role") == "director_iqac"
