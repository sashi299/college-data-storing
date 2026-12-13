"""DEMO_PUBLIC guard for the public read-only demo.

Pure environment logic (no Streamlit, no database) so the rules are
unit-testable: forced demo mode, refusal of pilot mode, the visible page
list, and the auto sign-in role. The public app has no sign-in form and
no showing of any user name; it simply runs as a read-only viewer.
"""

PUBLIC_ENV = "DEMO_PUBLIC"

# Only this page exists in the public demo. Everything else (entry,
# imports, wizard, calculator editing, backup/delete, Student Success,
# credential screens) is disabled and absent from demo_public/.
VISIBLE_PAGES = ("Overview",)
DISABLED_PAGES = (
    "Data Entry",
    "Attainment Calculator",
    "Reconcile with Faculty Sheet",
    "Faculty Import Wizard",
    "Student Success",
    "Backup and Delete",
    "Change Password",
)

# Auto viewer: role + department scope only. No user name, no secret.
AUTO_LOGIN_ROLE = "director_iqac"
AUTO_LOGIN_USER = {"role": AUTO_LOGIN_ROLE, "department_code": "ALL"}


def _truthy(value):
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


def is_public(env=None):
    env = {} if env is None else env
    import os

    source = os.environ if env is None else env
    return _truthy(source.get(PUBLIC_ENV, ""))


def resolve_mode(env=None):
    """Return the effective mode.

    With DEMO_PUBLIC=1 a pilot request is refused (RuntimeError) and
    anything else resolves to demo. Without the flag the requested
    mode passes through (demo default).
    """
    import os

    source = os.environ if env is None else env
    mode = str(source.get("APP_MODE", "demo") or "demo").strip().lower()
    if _truthy(source.get(PUBLIC_ENV, "")):
        if mode == "pilot":
            raise RuntimeError(
                "DEMO_PUBLIC=1 refuses pilot mode: the public demo is demo-only"
            )
        return "demo"
    return mode if mode in ("demo", "pilot") else "demo"


def visible_pages(env=None):
    """Page titles available: public builds see only the overview."""
    if is_public(env):
        return list(VISIBLE_PAGES)
    return list(VISIBLE_PAGES) + list(DISABLED_PAGES)
