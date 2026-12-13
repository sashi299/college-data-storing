"""Synthetic demo seeding for demo mode only (never pilot/production).

Ensures a fresh demo DB has synthetic data (via scripts/generate_demo_data.py)
and the seeded demo login users. Password material here is SHA-256 hash
constants only (demo accounts, synthetic data). Pilot mode never calls this:
production guard refuses demo credentials there.
"""
import subprocess
import sys
from pathlib import Path

# (username, sha256(password_hash), role, department_code) — demo users only.
DEMO_USERS = [
    ('examcell', '8603a4d7628e02fcbcb3b06fc8b07238378a95eef1e6936e567e9329141f0515', 'exam_cell', 'ALL'),
    ('hod_csd', '569a00288811f6d8503daf17da5f8d5ae77ae5f240c89ef6b8e2aa4fbccce9ab', 'hod', 'CSD'),
    ('iqac', '2795b1dec45335b11781b0de0c233236845e03bda344d19a97812fc1cc2e538e', 'director_iqac', 'ALL'),
    ('mentor1', 'eed992d4b644ec34e23bf00658ea52038569bd98ce677b88fbbb85e0fc8ae335', 'mentor', 'CSD'),
    ('mentor2', 'eed992d4b644ec34e23bf00658ea52038569bd98ce677b88fbbb85e0fc8ae335', 'mentor', 'CSD'),
    ('tpo', 'eb2056eb0326c65a89491589cb8dcf0ee8d0e836e26789a892b344f9ba36e3ed', 'tpo', 'ALL')
]


def seed_demo_users_if_empty(conn):
    n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if n:
        return 0
    conn.executemany(
        "INSERT OR IGNORE INTO users (username, password_hash, role, department_code) VALUES (?,?,?,?)",
        DEMO_USERS)
    conn.commit()
    return len(DEMO_USERS)


def _needs_seed(db_path):
    if not db_path.exists():
        return True
    import sqlite3
    conn = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "users" not in tables or "courses" not in tables:
            return True
        users = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        courses = conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0]
        return users == 0 or courses == 0
    except sqlite3.Error:
        return True
    finally:
        conn.close()


def ensure_demo_seed(root):
    """Generate synthetic demo DB + demo users when missing (demo mode)."""
    from src.db import current_mode, get_connection, init_schema, resolve_db_path
    if current_mode() != "demo":
        return False
    root = Path(root)
    if _needs_seed(resolve_db_path()):
        gen = root / "scripts" / "generate_demo_data.py"
        if gen.exists():
            subprocess.run([sys.executable, str(gen)], cwd=str(root), check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    conn = get_connection()
    try:
        init_schema(conn)
        seed_demo_users_if_empty(conn)
    finally:
        conn.close()
    return True
