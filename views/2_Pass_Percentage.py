"""Page 2 — Pass % by department & semester + attendance-vs-pass% chart."""
import sys
from pathlib import Path

import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import (  # noqa: E402
    page_setup, load_df, dept_filter, how_calculated, incomplete_banner, kpi_cards,
)
from src.metrics import pass_percent_by, attendance_vs_pass, add_pass_flag  # noqa: E402
from src.db import get_config  # noqa: E402

user = page_setup("Pass % & Attendance", "Pass rates and attendance, with the denominator stated on every number")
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
attendance = load_df("SELECT * FROM attendance")
attendance, _ = dept_filter(user, attendance)
if len(results) == 0:
    st.warning("No result rows in scope. Run: python scripts/generate_demo_data.py")
    st.stop()

with st.expander("Filters", expanded=False):
    c1, c2 = st.columns(2)
    with c1:
        depts = st.multiselect("Department", allowed, default=allowed)
    with c2:
        years = st.multiselect("Academic year", sorted(results["academic_year"].unique()),
                               default=sorted(results["academic_year"].unique()))
    from src.settings import save_definitions as _save_defs2  # noqa: E402
    _den_now = cfg.get("pass_denominator_mode", "appeared")
    _den_sel = st.selectbox(
        "Pass % denominator", ["appeared", "enrolled"],
        index=["appeared", "enrolled"].index(_den_now) if _den_now in ("appeared", "enrolled") else 0,
        format_func=lambda v: ("Appeared — students with a result record"
                               if v == "appeared"
                               else "Enrolled — all enrolled students (needs roster)"),
        help="appeared = rows present in results. enrolled = all enrolled students "
             "(needs a roster; while no roster is loaded the enrolled basis is incomplete). "
             "See docs/definitions-to-lock.md.",
        key="pass_den_sel")
    if _den_sel != _den_now:
        _save_defs2({"pass_denominator_mode": _den_sel}, actor=user["username"])
        st.rerun()
    if _den_sel == "enrolled":
        st.warning("Enrolled denominator selected, but no enrolled roster is loaded in this DB — "
                   "the pass % below therefore uses the appeared basis and is INCOMPLETE for the enrolled definition.")

f = results[results["department_code"].isin(depts) & results["academic_year"].isin(years)]
fa = attendance[attendance["department_code"].isin(depts) & attendance["academic_year"].isin(years)] \
    if len(attendance) else attendance
incomplete_banner(len(f) == 0, "filters returned no rows.")
if len(f) == 0:
    st.stop()

flagged = add_pass_flag(f, pass_pct)
overall_pass = 100.0 * float(flagged["is_pass"].mean())
students_total = int(flagged["demo_roll"].nunique())
all_pass_students = int(flagged.groupby("demo_roll")["is_pass"].all().sum())
att_pct = (100.0 * float(fa["attended_sessions"].sum()) / float(fa["total_sessions"].sum())
           if len(fa) and float(fa["total_sessions"].sum()) else None)
kpi_cards([
    {"label": "Pass rate", "value": f"{overall_pass:.1f}", "unit": "%",
     "meta": f"of {len(flagged):,} result records",
     "hint": f"Records at or above {pass_pct:g}% of maximum marks."},
    {"label": "Students passing every subject", "value": f"{all_pass_students:,}", "unit": "students",
     "meta": f"of {students_total:,} students in scope · "
             f"{100.0 * all_pass_students / students_total:.1f}%",
     "hint": "No subject below the pass threshold for that student."},
    {"label": "Attendance", "value": ("—" if att_pct is None else f"{att_pct:.1f}"), "unit": "%",
     "meta": ("no attendance rows in scope" if att_pct is None
              else f"of {int(fa['total_sessions'].sum()):,} sessions"),
     "hint": "Attended sessions divided by total sessions in the filtered scope."},
    {"label": "Students in scope", "value": f"{students_total:,}", "unit": "students",
     "meta": "after the selected filters",
     "hint": "Distinct roll numbers in the filtered result records."},
])
st.caption(f"Denominator definition: **{_den_sel}** (saved in DB config).")

pp = pass_percent_by(f, pass_pct, ("department_code", "semester"))
st.plotly_chart(px.bar(pp, x="department_code", y="pass_percent", color="semester",
                       title=f"Pass % by department & semester (pass ≥ {pass_pct}%) (DEMO)",
                       range_y=[0, 100]), use_container_width=True)
st.dataframe(pp, use_container_width=True, hide_index=True)
how_calculated(
    f"pass % = 100 * COUNT(rows with marks ≥ {pass_pct}% of max) / COUNT(all result rows), "
    f"grouped by department and semester. ACTIVE denominator definition (DB config): {_den_sel}"
    + (" — INCOMPLETE for enrolled basis (no roster loaded); numbers shown are appeared basis."
       if _den_sel == "enrolled" else " (appeared rows)."),
    "subject_results", "results")

st.subheader("Attendance vs Pass % (by department & semester)")
merged, inc = attendance_vs_pass(f, fa, pass_pct, ("department_code", "semester"))
incomplete_banner(inc, "some department/semester groups have results without attendance "
                       "(or vice-versa) — those points are missing, not zero.")
if len(merged):
    st.plotly_chart(px.scatter(merged, x="attendance_percent", y="pass_percent",
                               color="department_code", text="semester",
                               title="Attendance % vs Pass % (each point = dept × semester) (DEMO)"),
                    use_container_width=True)
    st.dataframe(merged, use_container_width=True, hide_index=True)
how_calculated(
    "attendance % = 100 * SUM(attended_sessions)/SUM(total_sessions); "
    "pass % as above; joined on department_code + semester. Correlation-looking "
    "patterns here are DESCRIPTIVE only — this chart does not prove attendance causes pass %.",
    "attendance + subject_results", "attendance",
    result_note="**Limitation:** demo generator gave stronger departments both higher attendance and higher marks, "
                "so an association is expected in dummy data. Real pilot must check the same join on real data.")
