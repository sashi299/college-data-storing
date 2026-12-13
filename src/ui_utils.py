"""Shared UI helpers: compact mode banner, KPI cards, data loading,
'How was this calculated?'. All numbers still come from src.metrics /
src.attainment / src.risk — this module only formats them.
"""
import html
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.db import get_connection, latest_upload_info, current_mode  # noqa: E402
from src.auth import allowed_departments  # noqa: E402
from src.time_log import (  # noqa: E402
    build_pilot_results_pdf_bytes, export_csv_bytes, load_time_log,
    projected_saved_minutes, record_manual_baseline, saved_summary,
    start_log, stop_log, time_summary,
)
from src.security import check_embedded_media, check_upload  # noqa: E402,F401  (re-exported for views)


def _session_timeout_minutes():
    try:
        from src.db import get_config
        return max(1, int(float(get_config().get("session_timeout_minutes", "30"))))
    except Exception:
        return 30


def check_session_timeout():
    """Log out when the configurable inactivity session limit is exceeded."""
    import time as _time

    from src.i18n import t as _t

    last = st.session_state.get("last_activity")
    now = _time.time()
    if last is not None and (now - last) > _session_timeout_minutes() * 60:
        st.session_state["user"] = None
        st.session_state.pop("last_activity", None)
        st.warning(_t("session_timeout", st.session_state.get("lang", "en")))
        st.stop()
    st.session_state["last_activity"] = now


ROLE_LABELS = {
    "director_iqac": "Director / IQAC",
    "hod": "Head of Department",
    "exam_cell": "Exam Cell",
    "tpo": "Training & Placement",
    "mentor": "Faculty Mentor",
}

_CSS = """
<style>
/* ---------- Calm college palette / typography ---------- */
:root { --ink:#15232B; --muted:#5C6B73; --line:#DDE7E9; --teal:#0F766E; }
.block-container { padding-top: 4.2rem !important; padding-bottom: 2.5rem !important;
                   max-width: 1380px; }
h1, .page-title { font-size: 1.75rem !important; line-height: 1.25 !important;
                  font-weight: 700 !important; margin: 0 0 .2rem 0 !important;
                  letter-spacing: -0.01em; color: var(--ink); }
h2 { font-size: 1.24rem !important; margin-top: 1.35rem !important; color: var(--ink); }
h3 { font-size: 1.06rem !important; color: var(--ink); }
p, li, label, .stMarkdown { color: var(--ink); }
.page-sub { color: var(--muted); font-size: .92rem; margin: .1rem 0 .55rem 0; }

/* ---------- Compact one-line mode banner (red = errors only) ---------- */
.mode-banner { display:flex; align-items:center; gap:.5rem;
  padding:.34rem .7rem; border-radius:.5rem;
  font-size:.82rem; font-weight:600; border:1px solid; margin-bottom:.7rem; }
.mode-banner.demo { background:#E8F4F2; border-color:#0F766E; color:#0B4F4A; }
.mode-banner.pilot { background:#FFF4E3; border-color:#B45309; color:#7C3E00; }
.mode-badge { font-size:.68rem; letter-spacing:.06em; text-transform:uppercase;
  padding:.12rem .42rem; border-radius:.35rem; background:rgba(255,255,255,.7);
  border:1px solid currentColor; }
.mode-help { margin-left:auto; cursor:help; font-weight:500; opacity:.8;
  font-size:.74rem; white-space:nowrap; }

/* ---------- KPI cards ---------- */
.kpi-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(200px, 1fr));
  gap:.7rem; margin:.35rem 0 .8rem 0; }
.kpi-card { background:#FFFFFF; border:1px solid var(--line); border-radius:.7rem;
  padding:.7rem .85rem .65rem .85rem; box-shadow:0 1px 2px rgba(21,35,43,.05);
  border-top:3px solid var(--teal); }
.kpi-label { font-size:.72rem; letter-spacing:.04em; text-transform:uppercase;
  color:var(--muted); font-weight:600; margin-bottom:.15rem; }
.kpi-value { font-size:1.55rem; line-height:1.15; font-weight:700; color:var(--ink); }
.kpi-unit { font-size:.78rem; font-weight:500; color:var(--muted); margin-left:.3rem; }
.kpi-meta { font-size:.76rem; color:#3E5058; margin-top:.18rem; }
.kpi-hint { font-size:.73rem; color:var(--muted); margin-top:.22rem; line-height:1.3; }

/* ---------- Multiselect chips: always readable white label on teal ---------- */
div[data-baseweb="select"] [data-baseweb="tag"] { background-color:#0F766E !important;
  color:#FFFFFF !important; border-radius:999px !important; min-width:max-content;
  max-width:100%; flex:0 0 auto !important; }
div[data-baseweb="select"] [data-baseweb="tag"] span,
div[data-baseweb="select"] [data-baseweb="tag"] div { color:#FFFFFF !important;
  white-space:nowrap; }
div[data-baseweb="select"] [data-baseweb="tag"] svg { fill:#FFFFFF !important; }
/* Let selected values wrap instead of crushing the last chip under the icons. */
div[data-baseweb="select"] > div > div:first-child { flex-wrap:wrap !important;
  overflow:visible !important; row-gap:.25rem; }
div[data-baseweb="select"] [data-baseweb="tag"] span[title] {
  overflow:visible !important; text-overflow:clip !important; }

/* Folded filters stay quiet; KPI numbers lead the page. */
div[data-testid="stExpander"] summary { font-weight:600; }
div[data-testid="stExpander"] { border-color:var(--line); }

/* Hide the deploy button (toolbarMode=minimal also hides it). */
[data-testid="stAppDeployButton"], .stDeployButton { display:none !important; }

@media (max-width: 700px) {
  .block-container { padding-left:.85rem !important; padding-right:.85rem !important; }
  h1, .page-title { font-size: 1.45rem !important; }
  .kpi-grid { grid-template-columns: 1fr; gap:.55rem; }
  .mode-banner { font-size:.74rem; flex-wrap:wrap; }
  .mode-help { margin-left:0; }
}
</style>
"""


def inject_theme():
    """Idempotent per run: palette, compact banner CSS, KPI cards, chip labels."""
    st.markdown(_CSS, unsafe_allow_html=True)


def friendly_role(user):
    role = (user or {}).get("role", "")
    if role == "hod" and (user or {}).get("department_code"):
        return f"Head of Department — {user['department_code']}"
    return ROLE_LABELS.get(role, role.replace("_", " ").title() or "User")


def kpi_cards(items):
    """Render compact KPI cards.

    Each item: label, value, unit='', meta='' (denominator / percentage),
    hint='' (plain-language explanation). Values are plain numbers/strings;
    calculations must already be done in src/* modules.
    """
    cards = []
    for it in items:
        label = html.escape(str(it.get("label", "")))
        value = html.escape(str(it.get("value", "—")))
        unit = html.escape(str(it.get("unit", "")))
        meta = html.escape(str(it.get("meta", "")))
        hint = html.escape(str(it.get("hint", "")))
        cards.append(
            '<div class="kpi-card">'
            f'<div class="kpi-label">{label}</div>'
            f'<div class="kpi-value">{value}<span class="kpi-unit">{unit}</span></div>'
            + (f'<div class="kpi-meta">{meta}</div>' if meta else "")
            + (f'<div class="kpi-hint">{hint}</div>' if hint else "")
            + "</div>")
    st.markdown('<div class="kpi-grid">' + "".join(cards) + "</div>",
                unsafe_allow_html=True)


def page_setup(title, subtitle=None):
    try:
        st.set_page_config(page_title=title, layout="wide")
    except Exception:
        # app.py (st.navigation host) already called set_page_config once for
        # this run — Streamlit forbids a second call. Title stays app-level.
        pass
    user = st.session_state.get("user")
    if not user:
        st.warning("Please log in on the home page first.")
        st.stop()
    check_session_timeout()
    inject_theme()

    if current_mode() == "pilot":
        st.markdown(
            '<div class="mode-banner pilot"><span class="mode-badge">Pilot</span>'
            '<span>PILOT MODE — real data, local only</span>'
            '<span class="mode-help" title="Real pilot data stays in the local '
            'git-ignored database on this machine. Screenshots, exports outside '
            'approved storage, and the public chatbot are out of scope. Every '
            'sensitive view is audit-logged.">ⓘ Details</span></div>',
            unsafe_allow_html=True)
    else:
        st.markdown(
            '<div class="mode-banner demo"><span class="mode-badge">Demo</span>'
            '<span>DEMO DATA — synthetic records only</span>'
            '<span class="mode-help" title="All names and roll numbers are '
            'synthetic (DEMO-...). Never enter real student data in demo mode. '
            'This internal dashboard is separate from the public chatbot and '
            'website widget.">ⓘ Details</span></div>',
            unsafe_allow_html=True)

    st.markdown(f'<h1 class="page-title">{html.escape(str(title))}</h1>',
                unsafe_allow_html=True)
    if subtitle:
        st.markdown(f'<div class="page-sub">{html.escape(str(subtitle))}</div>',
                    unsafe_allow_html=True)
    st.caption(f"Logged in as **{friendly_role(user)}**")
    return user


def show_time_log(task: str, course_code, user):
    """Start/Stop tracker (task='entry'|'report') + totals + CSV export."""
    key = f"time_log_active_{task}"
    st.subheader(f"⏱️ Time saved — {task} task")
    rows_n = st.number_input("Rows in this task (for the log)", 0, 100000, 0,
                             step=1, key=f"time_rows_{task}")
    active = st.session_state.get(key)
    col1, col2 = st.columns(2)
    if col1.button(f"▶ Start {task} timer", key=f"time_start_{task}", disabled=active is not None):
        st.session_state[key] = start_log(task, course_code or None,
                                          user.get("username"), int(rows_n))
        st.success("Timer started. Do the work, then Stop.")
        st.rerun()  # re-render so Stop enables immediately (buttons read state at top)
    if col2.button(f"⏹ Stop {task} timer", key=f"time_stop_{task}", disabled=active is None):
        stop_log(active, rows_count=int(rows_n))
        st.session_state[key] = None
        st.success("Timer stopped and logged.")
        st.rerun()
    # --- Manual baseline (self-reported) + evidence summary ---
    st.markdown("**Manual baseline (self-reported):** how long did this same task take manually last time?")
    bm1, bm2, bm3 = st.columns([1, 2, 1])
    baseline_minutes = bm1.number_input("Manual minutes", min_value=0.0, value=0.0, step=5.0,
                                        key=f"baseline_min_{task}")
    baseline_note = bm2.text_input("How was it measured? (e.g. 'timed last semester, 1 course')",
                                   key=f"baseline_note_{task}")
    if bm3.button("Record manual baseline", key=f"baseline_save_{task}"):
        if baseline_minutes and float(baseline_minutes) > 0:
            record_manual_baseline(course_code, float(baseline_minutes),
                                   baseline_note or None, user.get("username"))
            st.success("Manual baseline recorded. Summary below updated.")
        else:
            st.warning("Enter manual minutes (greater than 0) first — nothing recorded.")

    df = load_time_log()
    s = time_summary(df)
    st.caption(f"Total entry minutes: **{s['entry_minutes']}** · "
               f"report-generation minutes: **{s['report_minutes']}** · "
               f"open (unstopped) tasks: {s['open_tasks']} (app timers only)")
    summ = saved_summary(df)
    st.markdown("**Time saved summary — self-reported, indicative**")
    if len(summ["per_course"]):
        st.dataframe(summ["per_course"], use_container_width=True, hide_index=True)
    else:
        st.caption("No completed time entries yet.")
    n_courses = st.number_input("Courses per semester (projection N)", min_value=1, value=1,
                                step=1, key=f"proj_n_{task}")
    st.caption(f"Average saved per course (where both manual + app measured): "
               f"**{summ['avg_saved_per_course']}** minutes · "
               f"projected saved for {int(n_courses)} course(s): "
               f"**{projected_saved_minutes(summ, n_courses)}** minutes — self-reported, indicative.")
    st.download_button("⬇ One-page pilot results (PDF)", data=build_pilot_results_pdf_bytes(summ, int(n_courses)),
                       file_name="pilot_results_time_saved.pdf", mime="application/pdf",
                       key=f"pilot_results_pdf_{task}")
    with st.expander("Time log details + CSV export"):
        if len(df):
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            st.write("No time entries yet.")
        st.download_button("⬇ Export time log (CSV)", data=export_csv_bytes(df),
                           file_name=f"time_log_{task}.csv", mime="text/csv",
                           key=f"time_csv_{task}")


def load_df(query, params=()):
    conn = get_connection()
    try:
        return pd.read_sql_query(query, conn, params=params)
    finally:
        conn.close()


def dept_filter(user, df, col="department_code"):
    """Apply role scope: HoD sees own department only. Returns (filtered, codes)."""
    if df is None or len(df) == 0 or col not in df.columns:
        return df, []
    codes = sorted(df[col].dropna().unique().tolist())
    allowed = allowed_departments(user, codes)
    return df[df[col].isin(allowed)].copy(), allowed


def how_calculated(formula, source_table, dataset, result_note=None):
    """Mandatory expander on every chart: formula + source + date + completeness."""
    info = latest_upload_info(dataset)
    with st.expander("How was this calculated?"):
        st.markdown(f"**Formula:** {formula}")
        st.markdown(f"**Source table:** `{source_table}`")
        if info:
            st.markdown(
                f"**Latest source file:** `{info['source_file']}` · "
                f"**Uploaded:** {info['uploaded_at']} · **Rows:** {info['row_count']} · "
                f"**Status:** {info['status']}")
            if info["status"] != "ok":
                st.warning("⚠️ Latest upload is not marked ok — treat these numbers as **incomplete**.")
        else:
            st.warning("⚠️ No upload record found for this dataset — numbers are **incomplete**.")
        if result_note:
            st.markdown(result_note)


def incomplete_banner(is_incomplete, missing_msg):
    if is_incomplete:
        st.warning(f"⚠️ **Incomplete data:** {missing_msg} "
                   "Fix the source upload — the system will not guess a value.")
        return True
    return False
