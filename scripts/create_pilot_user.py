"""Create/update a PILOT-mode user in data/pilot_users.json (gitignored).

Usage (from project root):
    python scripts/create_pilot_user.py <username> <role> <department_code>
    e.g. python scripts/create_pilot_user.py hod_csd hod CSD
Roles: director_iqac | hod | exam_cell | tpo | mentor
The password is prompted (hidden) twice and stored ONLY as a salted
PBKDF2-HMAC-SHA256 hash (210k iterations). It is never printed.
"""
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.auth import pilot_users_path, save_pilot_user  # noqa: E402

ROLES = ("director_iqac", "hod", "exam_cell", "tpo", "mentor")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 3 or argv[1] not in ROLES:
        print("Usage: python scripts/create_pilot_user.py <username> <role> <department_code>")
        print("Roles:", ", ".join(ROLES))
        return 2
    username, role, department_code = argv
    pw1 = getpass.getpass("New password (hidden): ")
    pw2 = getpass.getpass("Confirm password (hidden): ")
    if pw1 != pw2:
        print("Passwords do not match. Nothing saved.")
        return 1
    if len(pw1) < 8:
        print("Password too short (minimum 8 characters). Nothing saved.")
        return 1
    rec = save_pilot_user(pilot_users_path(), username, pw1, role, department_code)
    print(f"Saved pilot user '{rec['username']}' role={rec['role']} dept={rec['department_code']} "
          f"to data/pilot_users.json (salted PBKDF2 hash only).")
    print("That file is gitignored and local-only. Delete it to remove all pilot logins.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
