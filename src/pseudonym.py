"""Salted-hash pseudonymization for real roll numbers at import time.

The salt lives only in data/pseudonym_salt.txt (gitignored, local machine).
Pseudonymized IDs look like PS-xxxxxxxxxxxx. The roll<->PS mapping itself
is never written to disk by default: keeping it would defeat the purpose,
and reconciliation works in pseudonym space on both sides.
"""
import hashlib
import secrets
from pathlib import Path

from src.db import ROOT

SALT_PATH = ROOT / "data" / "pseudonym_salt.txt"


def get_salt(salt_path=None) -> str:
    path = Path(salt_path) if salt_path else SALT_PATH
    if path.exists():
        salt = path.read_text(encoding="utf-8").strip()
        if salt:
            return salt
    salt = secrets.token_hex(16)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(salt, encoding="utf-8")
    return salt


def pseudonymize_roll(roll, salt=None, enabled=True, salt_path=None) -> str:
    raw = str(roll).strip()
    if not enabled or not raw:
        return raw
    use_salt = salt if salt is not None else get_salt(salt_path)
    digest = hashlib.sha256(f"{use_salt}:{raw}".encode("utf-8")).hexdigest()
    return f"PS-{digest[:12]}"
