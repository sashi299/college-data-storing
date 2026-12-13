"""Department overview (HoD / IQAC): all courses, CO level per course,
PO attainment rolled up across courses. Demo mode page (pilot nav shows
only Attainment + Data Entry). Numbers from src/attainment.py only.
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import page_setup, load_df, how_calculated, kpi_cards  # noqa: E402
from src.attainment import compute_attainment  # noqa: E402
from src.db import get_config  # noqa: E402
from src.settings import load_attainment_settings, set_config_values  # noqa: E402
from src.dept import RULES, rollup_po_attainment  # noqa: E402

user = page_setup("Department Overview", "Course-level CO attainment and PO roll-up, with the rule stated")
if user["role"] not in ("hod", "director_iqac"):
    st.error("Department Overview is for HoD / Director-IQAC roles only.")
    st.stop()

try:
    settings = load_attainment_settings()
except Exception as e:
    st.error(f"Attainment settings unavailable from DB config table: {e}")
    st.stop()

config = {k: settings[k] for k in
          ("target_percent", "level3_cutoff", "level2_cutoff", "level1_cutoff",
           "direct_weight", "indirect_weight", "attainment_method",
           "level_inclusivity", "rounding_mode", "rounding_decimals")}
config["settings_status"] = settings.get("settings_status", "")

courses = load_df("SELECT * FROM courses ORDER BY semester, code")
if user["role"] == "hod" and "department_code" in courses.columns:
    courses = courses[courses["department_code"] == user.get("department_code", "CSD")]
if len(courses) == 0:
    st.warning("No courses for this scope yet (incomplete). Import marks via Data Entry first.")
    st.stop()

# --- Roll-up rule (configurable, persisted in DB config, always labelled) ---
current_rule = str(get_config().get("po_rollup_rule", "simple_average"))
if current_rule not in RULES:
    current_rule = "simple_average"
with st.expander("Filters & roll-up rule", expanded=False):
    rule = st.selectbox(
        "PO roll-up rule across courses", list(RULES), index=list(RULES).index(current_rule),
        format_func=lambda v: ("Simple average — each course counts equally"
                               if v == "simple_average"
                               else "Weighted by students with marks"),
        help="simple_average: each course counts equally. "
             "weighted_by_students: weighted by students with marks per course. "
             "Both are documented local choices, not NBA-prescribed.")
    if st.button("Save roll-up rule to DB config"):
        set_config_values({"po_rollup_rule": rule}, actor=user["username"])
        st.success(f"Roll-up rule saved: {rule}. Future calculations use it.")
        st.rerun()

per_course = []
co_rows = []
complete_courses = 0
for _, c in courses.iterrows():
    code = str(c["code"])
    semester = c.get("semester", "") if hasattr(c, "get") else ""
    qm = load_df("SELECT demo_roll, assessment, question_id, marks_obtained, max_marks "
                 "FROM question_marks WHERE course_code = ?", (code,))
    cq = load_df("SELECT assessment, question_id, co_code FROM co_question_map WHERE course_code = ?",
                 (code,))
    cp = load_df("SELECT co_code, po_code, weight FROM co_po_map WHERE course_code = ?", (code,))
    ind = load_df("SELECT co_code, score_percent FROM indirect_scores WHERE course_code = ?", (code,))
    if len(cp):
        cp = cp.assign(weight=pd.to_numeric(cp["weight"], errors="coerce")).dropna(subset=["weight"])
    if len(qm) == 0 or len(cq) == 0:
        co_rows.append({"course_code": code, "semester": semester, "co_code": "—",
                        "combined_pct": None, "combined_level": None, "status": "incomplete (no marks/mapping)"})
        continue
    co_df, po_df, meta = compute_attainment(qm, cq, cp, ind, config)
    students = int(qm["demo_roll"].nunique()) if "demo_roll" in qm.columns else 0
    per_course.append({"course_code": code, "po_df": po_df, "students": students})
    status = "incomplete" if meta.get("incomplete") else "complete"
    if status == "complete":
        complete_courses += 1
    for _, r in (co_df.iterrows() if len(co_df) else []):
        co_rows.append({"course_code": code, "semester": semester, "co_code": r["co_code"],
                        "combined_pct": r["combined_pct"], "combined_level": r["combined_level"],
                        "status": status})

rollup = rollup_po_attainment(per_course, rule=rule, cfg=config)
kpi_cards([
    {"label": "Courses in scope", "value": f"{len(courses):,}", "unit": "courses",
     "meta": f"department scope: {user.get('department_code', 'ALL')}",
     "hint": "Courses listed in the local `courses` table for this role."},
    {"label": "Courses with complete results", "value": f"{complete_courses:,}", "unit": "courses",
     "meta": f"of {len(courses):,} courses · "
             f"{100.0 * complete_courses / len(courses):.1f}%",
     "hint": "Marks, CO-question map and indirect input present; incomplete courses are listed, not imputed."},
    {"label": "CO result rows", "value": f"{len(co_rows):,}", "unit": "rows",
     "meta": "one row per course × CO",
     "hint": "Combined direct + indirect attainment per CO, using DB settings."},
    {"label": "PO / PSO rows", "value": f"{len(rollup):,}", "unit": "rows",
     "meta": f"roll-up rule: {rule}",
     "hint": "Course CO attainment mapped through the CO-PO map and rolled up."},
])

st.subheader("CO attainment level per course")
co_table = pd.DataFrame(co_rows, columns=["course_code", "semester", "co_code", "combined_pct",
                                          "combined_level", "status"])
st.dataframe(co_table, use_container_width=True, hide_index=True)

st.subheader(f"PO/PSO attainment rolled up across courses — rule: {rule}")
if len(rollup):
    st.dataframe(rollup, use_container_width=True, hide_index=True)
else:
    st.write("No PO attainment available — incomplete (no course-level PO results).")

how_calculated(
    f"Per-course CO/PO attainment from src/attainment.py with DB settings "
    f"(target {config['target_percent']}, cutoffs {config['level3_cutoff']}/{config['level2_cutoff']}/"
    f"{config['level1_cutoff']}, weights {config['direct_weight']}/{config['indirect_weight']}, "
    f"{config['attainment_method']}, rounding {config['rounding_mode']}). "
    f"Department PO roll-up rule '{rule}': "
    + ("simple average of course-level PO attainments (each course counts equally)."
       if rule == "simple_average" else
       "course PO attainments weighted by students with marks in that course.")
    + " Labelled local choice — not an NBA-prescribed roll-up.",
    "question_marks + co_question_map + co_po_map + indirect_scores (+ DB config)",
    "question_marks")
