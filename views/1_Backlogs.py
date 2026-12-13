"""Page 1 — Backlogs by department / batch / semester / subject (trend)."""
import sys
from pathlib import Path

import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import (  # noqa: E402
    page_setup, load_df, dept_filter, how_calculated, incomplete_banner, kpi_cards,
)
from src.metrics import backlog_summary, add_pass_flag  # noqa: E402
from src.db import get_config  # noqa: E402

user = page_setup("Backlogs", "Subjects below the pass threshold, counted per record and per student")
if user["role"] == "tpo":
    st.error("TPO role: use Placement Funnel page.")
    st.stop()

cfg = get_config()
if "pass_percent" not in cfg:
    st.error("DB config missing pass_percent — run: python scripts/generate_demo_data.py")
    st.stop()
pass_pct = float(cfg["pass_percent"])

results = load_df("SELECT * FROM subject_results")
results, allowed = dept_filter(user, results)
if len(results) == 0:
    st.warning("No result rows in scope. Run: python scripts/generate_demo_data.py")
    st.stop()

with st.expander("Filters", expanded=False):
    c1, c2 = st.columns(2)
    with c1:
        depts = st.multiselect("Department", allowed, default=allowed)
        batches = st.multiselect("Batch", sorted(results["batch"].unique()), default=sorted(results["batch"].unique()))
    with c2:
        year_opt = st.selectbox("Academic year", sorted(results["academic_year"].unique()),
                                index=0, help="Select one academic year")
        sem_opt = st.selectbox("Semester", sorted(results["semester"].unique()),
                               index=0, help="Select one semester")
    _def_now = cfg.get("backlog_counting_mode", "subject_wise")
    _def_sel = st.selectbox(
        "Headline backlog definition", ["subject_wise", "student_wise"],
        index=["subject_wise", "student_wise"].index(_def_now) if _def_now in ("subject_wise", "student_wise") else 0,
        format_func=lambda v: ("Subject-wise — count every below-pass record"
                               if v == "subject_wise"
                               else "Student-wise — count each student once"),
        help="subject_wise counts backlog rows (a student can count many times); "
             "student_wise counts distinct students with at least one backlog. "
             "Both are shown on this page; this setting marks the headline definition "
             "(docs/definitions-to-lock.md).",
        key="backlog_def_sel")
    if _def_sel != _def_now:
        _save_defs({"backlog_counting_mode": _def_sel}, actor=user["username"])
        st.rerun()

f = results[results["department_code"].isin(depts) & results["academic_year"].isin([year_opt])
            & results["batch"].isin(batches) & results["semester"].isin([sem_opt])]
incomplete_banner(len(f) == 0, "filters returned no rows — cannot calculate backlogs.")
if len(f) == 0:
    st.stop()

flagged = add_pass_flag(f, pass_pct)
total_rows = len(flagged)
backlog_rows = int(flagged["is_backlog"].sum())
backlog_students = int(flagged.loc[flagged["is_backlog"], "demo_roll"].nunique())
students_total = int(flagged["demo_roll"].nunique())
pass_rows_pct = 100.0 * (total_rows - backlog_rows) / total_rows if total_rows else 0.0
kpi_cards([
    {"label": "Backlog subject rows", "value": f"{backlog_rows:,}", "unit": "records",
     "meta": f"of {total_rows:,} result records · {100.0 * backlog_rows / total_rows:.1f}%",
     "hint": "One record = one student in one subject scoring below the pass threshold."},
    {"label": "Students with a backlog", "value": f"{backlog_students:,}", "unit": "students",
     "meta": f"of {students_total:,} students in scope · {100.0 * backlog_students / students_total:.1f}%",
     "hint": "Distinct students with at least one subject below the pass threshold."},
    {"label": "Pass rate", "value": f"{pass_rows_pct:.1f}", "unit": "%",
     "meta": f"of {total_rows:,} result records",
     "hint": f"Records at or above {pass_pct:g}% of maximum marks."},
    {"label": "Students in scope", "value": f"{students_total:,}", "unit": "students",
     "meta": "after the selected filters",
     "hint": "Distinct roll numbers in the filtered result records."},
])
st.caption(f"Pass threshold in use: **{pass_pct}%** of max marks (config; IQAC to lock). "
           "Both counts are shown because they answer different questions — see definitions doc.")
st.caption(f"Headline definition: **{_def_sel}** (saved in DB config).")

by_dept = backlog_summary(f, pass_pct, ("department_code",))
st.plotly_chart(px.bar(by_dept, x="department_code", y="subjectwise_backlogs",
                       color="studentwise_backlog_students",
                       title="Backlogs by department (subject-wise count; colour = distinct students) (DEMO)"),
                use_container_width=True)
st.dataframe(by_dept, use_container_width=True, hide_index=True)
how_calculated(
    f"Row is a backlog iff marks_obtained < {pass_pct}% of max_marks. "
    "Subject-wise = COUNT(backlog rows). Student-wise = COUNT(DISTINCT demo_roll with ≥1 backlog row). "
    f"ACTIVE definition (DB config): {_def_sel}.",
    "subject_results", "results")

by_subject = backlog_summary(f, pass_pct, ("subject_code",)).sort_values("subjectwise_backlogs", ascending=False)
st.subheader("Top subjects by backlog count")
st.plotly_chart(px.bar(by_subject.head(12), x="subject_code", y="subjectwise_backlogs",
                       title="Backlog rows by subject (top 12 in current filter) (DEMO)"),
                use_container_width=True)
st.dataframe(by_subject.head(20), use_container_width=True, hide_index=True)
how_calculated("Same backlog rule, grouped by subject_code.", "subject_results", "results")

trend = backlog_summary(f, pass_pct, ("academic_year", "semester"))
st.subheader("Trend by academic year × semester")
if len(trend):
    st.plotly_chart(px.line(trend, x="semester", y="subjectwise_backlogs", color="academic_year",
                            markers=True, title="Backlog trend by semester (DEMO)"), use_container_width=True)
    st.dataframe(trend, use_container_width=True, hide_index=True)
    how_calculated("Same backlog rule, grouped by academic_year and semester.",
                   "subject_results", "results")
