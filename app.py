"""AITAM Internal Dashboard — public DEMO (Hugging Face Spaces).

Read-only viewer over seeded synthetic data. No sign-in form: the app
runs automatically as a read-only viewer role. Entry, imports, the data
wizard, backup/delete and Student Success do not exist in this build
(see guard.py). The demo database is generated at startup by the seeded
synthetic generator when it is missing (ephemeral on Spaces).

Run locally:  DEMO_PUBLIC=1 streamlit run app.py   (from this folder)
This public demo is not official NBA format reporting. Demo settings
are not confirmed by IQAC (DEMO DEFAULT).
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import guard  # noqa: E402  (resolves/refuses modes before any src import)

MODE = guard.resolve_mode()  # raises RuntimeError if pilot was requested
os.environ["APP_MODE"] = "demo"
os.environ["DEMO_PUBLIC"] = "1"

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

st.set_page_config(page_title="AITAM Internal Dashboard (DEMO)", layout="wide")
st.session_state["user"] = dict(guard.AUTO_LOGIN_USER)


@st.cache_resource(show_spinner="Preparing synthetic demo data…")
def ensure_demo_db():
    """Generate the seeded synthetic demo DB at startup if missing."""
    from src.db import resolve_db_path

    db_path = resolve_db_path()
    if not db_path.exists():
        env = dict(os.environ, APP_MODE="demo", DEMO_PUBLIC="1")
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "generate_demo_data.py")],
            cwd=str(ROOT), env=env, check=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
    return str(db_path)


ensure_demo_db()

from src.attainment import compute_attainment  # noqa: E402
from src.db import get_connection  # noqa: E402
from src.report import build_report_excel_bytes, build_report_pdf_bytes, co_po_matrix  # noqa: E402
from src.settings import ATTAINMENT_KEYS, load_attainment_settings  # noqa: E402
from src.ui_utils import inject_theme  # noqa: E402


def load_df(sql, params=()):
    conn = get_connection()
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


inject_theme()
st.markdown(
    '<div class="mode-banner demo"><span class="mode-badge">Demo</span>'
    '<span>DEMO DATA — synthetic records only</span>'
    '<span class="mode-help">Public demo · read-only viewer</span></div>',
    unsafe_allow_html=True)
st.markdown('<h1 class="page-title">AITAM Internal Dashboard — Public Demo</h1>',
            unsafe_allow_html=True)
st.caption(
    "Public read-only demo. This public demo is not official NBA format reporting. "
    "Demo settings are not confirmed by IQAC (DEMO DEFAULT).")
st.caption(
    "Entry, uploads, imports, the data wizard, backup/delete and Student Success "
    "are disabled in this public demo.")

settings = load_attainment_settings()
config = {k: settings[k] for k in ATTAINMENT_KEYS}
config["settings_status"] = settings.get("settings_status", "")

courses = load_df("SELECT code, name FROM courses ORDER BY code")
if len(courses) == 0:
    st.error("Synthetic demo data is unavailable.")
    st.stop()
codes = courses["code"].tolist()
course_code = st.selectbox(
    "Course", codes, index=codes.index("CSD301") if "CSD301" in codes else 0)

qm = load_df("SELECT demo_roll, assessment, question_id, marks_obtained, max_marks "
             "FROM question_marks WHERE course_code = ?", (course_code,))
cq = load_df("SELECT assessment, question_id, co_code FROM co_question_map WHERE course_code = ?",
             (course_code,))
cp = load_df("SELECT co_code, po_code, weight FROM co_po_map WHERE course_code = ?", (course_code,))
ind = load_df("SELECT co_code, score_percent FROM indirect_scores WHERE course_code = ?", (course_code,))
cq = cq.dropna(subset=["assessment", "question_id", "co_code"])
cp = cp.dropna(subset=["co_code", "po_code", "weight"])

co_df, po_df, meta = compute_attainment(qm, cq, cp, ind, config)
if meta.get("incomplete"):
    st.warning("Incomplete demo calculation: " + " ".join(meta.get("warnings", [])))
else:
    st.success("Calculation complete (deterministic, seeded synthetic data).")

c1, c2, c3 = st.columns(3)
c1.metric("COs assessed", f"{len(co_df)}")
c2.metric("Weak COs", f"{int(co_df['is_weak'].sum()) if len(co_df) and 'is_weak' in co_df else 0}")
c3.metric("Students with data", f"{int(co_df['students_with_data'].max()) if len(co_df) and 'students_with_data' in co_df else 0}")

st.subheader("CO attainment")
_co_cols = [c for c in ("co_code", "direct_pct", "indirect_pct", "combined_pct",
                        "combined_level", "is_weak", "students_with_data") if c in co_df.columns]
st.table(co_df[_co_cols] if _co_cols else co_df)
st.subheader("PO/PSO attainment")
_po_cols = [c for c in ("po_code", "attainment_pct", "level", "cos_contributing") if c in po_df.columns]
st.table(po_df[_po_cols] if _po_cols else po_df)
st.subheader("CO-PO mapping (weights)")
st.table(co_po_matrix(cp))

with st.expander("Settings used (read-only)"):
    st.caption(
        f"Status: {config.get('settings_status', '')} · "
        f"Target {config['target_percent']}% · "
        f"L3/L2/L1 {config['level3_cutoff']}/{config['level2_cutoff']}/{config['level1_cutoff']} · "
        f"Direct/Indirect {config['direct_weight']}/{config['indirect_weight']} · "
        f"Method {config['attainment_method']} · "
        f"Rounding {config['rounding_mode']} ({config['rounding_decimals']} dp) · "
        f"Inclusivity {config['level_inclusivity']}")

title_block = {
    "report_institution": "AITAM",
    "report_department": "Computer Science & Data Science (CSE-DS)",
    "report_program": "B.Tech CSE-DS",
    "report_course_code": course_code,
}
st.download_button(
    "Download Excel report (DEMO DATA)",
    data=build_report_excel_bytes(co_df, po_df, cp, meta, title_block, course_code, mode="demo"),
    file_name=f"attainment_{course_code}.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
st.download_button(
    "Download PDF report (DEMO DATA)",
    data=build_report_pdf_bytes(co_df, po_df, cp, meta, title_block, course_code, mode="demo"),
    file_name=f"attainment_{course_code}.pdf",
    mime="application/pdf")

st.caption(
    "DEMO DATA — synthetic records only. The demo database is generated at "
    "startup from the seeded synthetic generator; nothing entered here is saved.")
