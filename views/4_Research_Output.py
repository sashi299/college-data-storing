"""Page 4 — Research output by department (publications, patents)."""
import sys
from pathlib import Path

import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import (  # noqa: E402
    page_setup, load_df, dept_filter, how_calculated, incomplete_banner, kpi_cards,
)
from src.metrics import research_pivot  # noqa: E402

user = page_setup("Research Output", "Publications and patents recorded per department and academic year")
if user["role"] in ("tpo", "exam_cell"):
    st.error("This page is for Director/IQAC and HoD roles in the demo.")
    st.stop()

research = load_df("SELECT * FROM research_outputs")
research, allowed = dept_filter(user, research)
if len(research) == 0:
    st.warning("No research rows in scope. Run: python scripts/generate_demo_data.py")
    st.stop()

with st.expander("Filters", expanded=False):
    c1, c2 = st.columns(2)
    with c1:
        depts = st.multiselect("Department", allowed, default=allowed)
    with c2:
        years = st.multiselect("Academic year", sorted(research["academic_year"].unique()),
                               default=sorted(research["academic_year"].unique()))
f = research[research["department_code"].isin(depts) & research["academic_year"].isin(years)]
incomplete_banner(len(f) == 0, "no research rows for the selected filters.")
if len(f) == 0:
    st.stop()

counts = f.groupby("output_type")["count"].sum()
pubs = int(counts.get("publication", 0))
pats = int(counts.get("patent", 0))
kpi_cards([
    {"label": "Publications", "value": f"{pubs:,}", "unit": "records",
     "meta": f"of {pubs + pats:,} research records in scope",
     "hint": "Count of publication records; no quality or citation weighting."},
    {"label": "Patents", "value": f"{pats:,}", "unit": "records",
     "meta": f"of {pubs + pats:,} research records in scope",
     "hint": "Count of patent records; no quality or commercialisation weighting."},
    {"label": "Departments contributing", "value": f"{f['department_code'].nunique():,}", "unit": "departments",
     "meta": f"across {f['academic_year'].nunique():,} academic year(s)",
     "hint": "Departments with at least one record in the current filter."},
    {"label": "Total research records", "value": f"{pubs + pats:,}", "unit": "records",
     "meta": "sum of the filtered counts",
     "hint": "Publications plus patents; the source table stores one count per row."},
])

piv = research_pivot(f)
cols = [c for c in piv.columns if c != "department_code"]
st.plotly_chart(px.bar(piv, x="department_code", y=cols, barmode="group",
                       title="Publications & patents by department (DEMO counts)"),
                use_container_width=True)
st.dataframe(piv, use_container_width=True, hide_index=True)
how_calculated(
    "Counts are SUM(count) from research_outputs grouped by department and output_type "
    "(publication / patent), for the selected academic years. No quality weighting is applied.",
    "research_outputs", "research")

trend = (f.groupby(["academic_year", "output_type"], as_index=False)["count"].sum())
st.subheader("Trend by academic year")
st.plotly_chart(px.line(trend, x="academic_year", y="count", color="output_type",
                        markers=True, title="Research output trend (DEMO)"), use_container_width=True)
st.dataframe(trend, use_container_width=True, hide_index=True)
how_calculated("Same SUM(count), grouped by academic_year and output_type.",
               "research_outputs", "research")
