"""AITAM Internal Institutional Dashboard — DEMO (separate from public chatbot).

Entry point: demo login -> role-filtered, sectioned navigation (st.navigation).
NEVER put real student data in this demo DB. See README warning.
Run:  streamlit run app.py
"""
import html
import os
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1] if Path(__file__).parent.name == "views" else Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.db import get_connection, get_config, init_schema, current_mode, load_audit_log  # noqa: E402
from src.auth import authenticate, can_access  # noqa: E402
from src.ui_utils import friendly_role, inject_theme  # noqa: E402

st.set_page_config(page_title="AITAM Internal Dashboard (DEMO)", layout="wide")

if "user" not in st.session_state:
    st.session_state["user"] = None

MODE = current_mode()

# Production (LAN pilot) guard: refuses to start on demo credentials,
# unconfirmed settings, wrong mode, or non-localhost bind without HTTPS proxy.
from src.production_guard import enforce_production, is_production  # noqa: E402
if is_production():
    try:
        _prod_warnings = enforce_production(ROOT)
    except RuntimeError as _prod_err:
        st.error(str(_prod_err))
        st.stop()
    for _w in _prod_warnings:
        st.warning(_w)

# Demo mode only (never pilot/production): ensure synthetic demo DB + demo
# users exist so a fresh cloud/ephemeral deployment can log in. Seeding is
# skipped entirely in production, and the production guard above refuses
# demo credentials in pilot mode.
if MODE == "demo" and not is_production():
    from src.demo_seed import ensure_demo_seed  # noqa: E402
    try:
        ensure_demo_seed(ROOT)
    except Exception as _seed_err:
        st.warning(f"Demo seed unavailable: {_seed_err}")

if st.session_state["user"] is None:
    inject_theme()
    if MODE == "pilot":
        st.markdown(
            '<div class="mode-banner pilot"><span class="mode-badge">Pilot</span>'
            '<span>PILOT MODE — real data, local only</span>'
            '<span class="mode-help" title="Pilot logins are local only '
            '(data/pilot_users.json). No pilot passwords are documented. '
            'This internal system is not the public chatbot.">ⓘ Details</span></div>',
            unsafe_allow_html=True)
    else:
        st.markdown(
            '<div class="mode-banner demo"><span class="mode-badge">Demo</span>'
            '<span>DEMO DATA — synthetic records only</span>'
            '<span class="mode-help" title="Synthetic records only. Demo users '
            'are documented in the README. If login fails, run '
            'python scripts/generate_demo_data.py. This internal pilot is not '
            'the public chatbot/website widget.">ⓘ Details</span></div>',
            unsafe_allow_html=True)
    st.markdown('<h1 class="page-title">AITAM Internal Dashboard</h1>',
                unsafe_allow_html=True)
    st.caption(f"{MODE.upper()} mode · internal attainment")
    with st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in", type="primary")
    if submitted:
        conn = get_connection()
        init_schema(conn)
        try:
            user = authenticate(conn, username, password)
        finally:
            conn.close()
        if user:
            st.session_state["user"] = user
            import time as _time
            st.session_state["last_activity"] = _time.time()
            st.rerun()
        else:
            st.error("Invalid username/password (or demo DB not generated yet).")
    st.stop()

user = st.session_state["user"]
role = user["role"]

# key: (path, title, icon) — no numeric prefixes in the visible UI.
PAGE_DEFS = {
    "backlogs": ("views/1_Backlogs.py", "Backlogs", "📚"),
    "pass": ("views/2_Pass_Percentage.py", "Pass % & Attendance", "📊"),
    "placements": ("views/3_Placement_Funnel.py", "Placement Funnel", "💼"),
    "research": ("views/4_Research_Output.py", "Research Output", "🔬"),
    "whatif": ("views/5_NIRF_WhatIf.py", "What-If (NIRF proxy)", "🧮"),
    "attainment": ("views/6_Attainment_Calculator.py", "Attainment Calculator", "🎯"),
    "data_entry": ("views/7_Data_Entry.py", "Data Entry", "⌨️"),
    "reconcile": ("views/8_Reconcile.py", "Reconcile with Faculty Sheet", "🧾"),
    "dept_overview": ("views/9_Department_Overview.py", "Department Overview", "🏫"),
    "faculty_wizard": ("views/10_Faculty_Import_Wizard.py", "Faculty Import Wizard", "🧙"),
    "risk": ("views/11_Student_Success.py", "Student Success", "🌱"),
    "change_password": ("views/12_Change_Password.py", "Change Password", "🔑"),
}

SECTIONS = {
    "Overview": ["backlogs", "pass", "placements", "research"],
    "Accreditation": ["attainment", "reconcile", "dept_overview", "whatif", "faculty_wizard"],
    "Student Success": ["risk"],
    "Admin": ["data_entry", "change_password"],
}
SECTION_ORDER = list(SECTIONS)

if MODE == "pilot" and user.get("must_change_password"):
    # First login with an installer-set temporary password: change it first.
    st.warning("You must change your password before using the dashboard.")
    keys = ["change_password"]
elif MODE == "pilot":
    # Pilot mode: Attainment + Data Entry + Faculty Wizard + Student Success
    # (HoD/IQAC/mentor), demo dashboard pages hidden.
    if role in ("hod", "director_iqac", "mentor"):
        keys = ["attainment", "faculty_wizard", "risk", "data_entry", "change_password"]
    elif role == "exam_cell":
        keys = ["attainment", "faculty_wizard", "data_entry", "change_password"]
    else:
        keys = ["change_password"]
else:
    keys = [k for k in PAGE_DEFS if can_access(role, k)]
    if role == "director_iqac":
        # Director/IQAC oversight role does not enter data or run the wizard.
        keys = [k for k in keys if k not in ("data_entry", "faculty_wizard")]

sections = {}
for section in SECTION_ORDER:
    pages = [st.Page(str(ROOT / PAGE_DEFS[k][0]), title=PAGE_DEFS[k][1],
                     icon=PAGE_DEFS[k][2], url_path=k)
             for k in SECTIONS[section] if k in keys]
    if pages:
        sections[section] = pages

if not sections:
    st.error(f"Role '{role}' has no pages in this mode.")
    st.stop()

from src.i18n import t as _t  # noqa: E402

lang_default = st.session_state.get("lang", "en")
_lang = st.sidebar.selectbox(
    _t("language", lang_default), ["en", "te"],
    format_func=lambda v: "English" if v == "en" else "తెలుగు",
    key="lang_select", help="Interface language. Numbers/formulas stay English.")
st.session_state["lang"] = _lang

st.sidebar.caption(f"Logged in as **{friendly_role(user)}**")
if st.sidebar.button(_t("logout", _lang)):
    st.session_state["user"] = None
    st.rerun()

# Technical scope + session details live at the sidebar bottom, not the page.
try:
    _timeout_min = max(1, int(float(get_config().get("session_timeout_minutes", "30"))))
except Exception:
    _timeout_min = 30
with st.sidebar.expander("Session & scope", expanded=False):
    st.caption(
        f"**Mode:** {MODE.upper()}  \n"
        f"**Role:** {friendly_role(user)}  \n"
        f"**Department scope:** {user.get('department_code', 'ALL')}  \n"
        f"**Session timeout:** {_timeout_min} min inactivity")

if role == "director_iqac":
    # Audit log is shown to the IQAC role only (imports, settings, deletes, exports).
    with st.sidebar.expander("Audit log (IQAC only)"):
        try:
            _audit = load_audit_log()
            if len(_audit):
                st.dataframe(_audit.head(50), use_container_width=True, hide_index=True)
            else:
                st.caption("No audit entries yet.")
        except Exception as e:
            st.caption(f"Audit log unavailable: {e}")

pg = st.navigation(sections, position="sidebar")
pg.run()
