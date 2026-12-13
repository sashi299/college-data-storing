"""Change password (demo DB users + pilot JSON users)."""
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import page_setup  # noqa: E402
from src.db import get_connection, current_mode, write_audit  # noqa: E402
from src.auth import _authenticate_once, hash_password, save_pilot_user, pilot_users_path  # noqa: E402

from src.i18n import t  # noqa: E402

user = page_setup(t("change_pw_title", st.session_state.get("lang", "en")))
_lang = st.session_state.get("lang", "en")

current = st.text_input(t("current_pw", _lang), type="password",
                        help="Your current login password.")
new_pw = st.text_input(t("new_pw", _lang), type="password",
                       help="At least 8 characters.")
confirm = st.text_input(t("confirm_pw", _lang), type="password")

if st.button(t("change_pw_btn", _lang), type="primary"):
    if new_pw != confirm:
        st.error(t("pw_mismatch", _lang))
    elif len(new_pw) < 8:
        st.error(t("pw_too_short", _lang))
    else:
        conn = get_connection()
        try:
            verified = _authenticate_once(conn, user["username"], current)
            if not verified:
                st.error(t("pw_wrong", _lang))
            elif current_mode() == "pilot":
                save_pilot_user(pilot_users_path(), user["username"], new_pw,
                                user["role"], user.get("department_code", "ALL"),
                                must_change_password=False)
                st.session_state["user"]["must_change_password"] = False
                write_audit(conn, user["username"], "change_password", "users", "pilot")
                st.success(t("pw_changed", _lang))
            else:
                conn.execute("UPDATE users SET password_hash=? WHERE username=?",
                             (hash_password(new_pw), user["username"]))
                write_audit(conn, user["username"], "change_password", "users", "demo")
                conn.commit()
                st.success("Password changed (demo).")
        finally:
            conn.close()
