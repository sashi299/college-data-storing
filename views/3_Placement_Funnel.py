"""Page 3 — Placement funnel: eligible -> attended -> selected -> joined."""
import sys
from pathlib import Path

import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import (  # noqa: E402
    page_setup, load_df, dept_filter, how_calculated, incomplete_banner, kpi_cards,
)
from src.metrics import placement_funnel_by_department, placement_by_company  # noqa: E402

user = page_setup("Placement Funnel", "Eligible → attended → selected → joined, with the denominator stated")
if user["role"] == "exam_cell":
    st.error("Exam Cell role: use Backlogs / Pass % pages.")
    st.stop()

placements = load_df("SELECT * FROM placements")
placements, allowed = dept_filter(user, placements)
if len(placements) == 0:
    st.warning("No placement rows in scope. Run: python scripts/generate_demo_data.py")
    st.stop()

with st.expander("Filters", expanded=False):
    depts = st.multiselect("Department", allowed, default=allowed)
f = placements[placements["department_code"].isin(depts)]
incomplete_banner(len(f) == 0, "no placement rows for the selected departments.")
if len(f) == 0:
    st.stop()

funnel = placement_funnel_by_department(f)
eligible = int(funnel["eligible"].sum())
attended = int(funnel["attended"].sum())
selected = int(funnel["selected"].sum())
joined = int(funnel["joined"].sum())
kpi_cards([
    {"label": "Eligible students", "value": f"{eligible:,}", "unit": "students",
     "meta": "of the filtered placement records",
     "hint": "Final-batch students present in the placement table."},
    {"label": "Attended at least one drive", "value": f"{100.0 * attended / eligible:.1f}", "unit": "%",
     "meta": f"{attended:,} of {eligible:,} eligible students",
     "hint": "Students who reached the attended stage or beyond."},
    {"label": "Selected", "value": f"{100.0 * selected / eligible:.1f}", "unit": "%",
     "meta": f"{selected:,} of {eligible:,} eligible students",
     "hint": "Students who reached the selected stage or joined."},
    {"label": "Joined", "value": f"{100.0 * joined / eligible:.1f}", "unit": "%",
     "meta": f"{joined:,} of {eligible:,} eligible students",
     "hint": "Students who joined a role. Denominator is eligible students, not attendees."},
])
melted = funnel.melt(id_vars=["department_code", "joined_of_eligible_pct"],
                     value_vars=["eligible", "attended", "selected", "joined"],
                     var_name="stage", value_name="students")
order = {"eligible": 0, "attended": 1, "selected": 2, "joined": 3}
melted["stage"] = melted["stage"].astype("category").cat.set_categories(
    sorted(melted["stage"].unique(), key=lambda s: order.get(s, 99)), ordered=True)
st.plotly_chart(px.bar(melted, x="department_code", y="students", color="stage",
                       barmode="group", title="Placement funnel counts by department (DEMO)"),
                use_container_width=True)
st.dataframe(funnel, use_container_width=True, hide_index=True)
how_calculated(
    "One DEMO row per student = furthest stage reached. eligible=all rows; "
    "attended=stage≥attended; selected=stage≥selected; joined=stage=joined. "
    "joined_of_eligible_pct = 100*joined/eligible. Other denominators "
    "(of eligible-to-place, of passed-out) are options in docs/definitions-to-lock.md.",
    "placements", "placements")

st.subheader("By company (DEMO companies)")
by_company = placement_by_company(f)
if len(by_company):
    st.plotly_chart(px.bar(by_company, x="company", y=["attended", "selected", "joined"],
                           barmode="group", title="Attended / selected / joined by company (DEMO)"),
                    use_container_width=True)
    st.dataframe(by_company, use_container_width=True, hide_index=True)
    how_calculated(
        "Grouped by company over rows whose furthest stage reached at least that stage; "
        "company is only set once a student attended (demo generator rule).",
        "placements", "placements")
else:
    st.warning("⚠️ Incomplete: no attended/selected/joined rows — company view cannot be calculated.")
