"""Page 5 — What-if: backlog reduction -> NIRF Graduation Outcomes PROXY.

This is a simplified estimate model, NOT an official NIRF score prediction.
All assumptions are shown on the page and are editable sliders.
"""
import sys
from pathlib import Path

import plotly.express as px
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import (  # noqa: E402
    page_setup, load_df, dept_filter, how_calculated, incomplete_banner, kpi_cards,
)
from src.metrics import backlog_summary, placement_funnel_by_department, nirf_whatif  # noqa: E402
from src.db import get_config  # noqa: E402

user = page_setup("What-If (NIRF proxy)", "A labelled estimate of graduation outcomes — not an official NIRF score")
if user["role"] in ("tpo", "exam_cell"):
    st.error("This page is for Director/IQAC and HoD roles in the demo.")
    st.stop()

st.warning("⚠️ **ESTIMATE MODEL — not an official NIRF prediction.** "
           "Simplified proxy only; salary and other NIRF inputs are held constant/ignored. "
           "Assumptions below are yours to change and must be agreed with IQAC before any real use.")

cfg = get_config()
if "pass_percent" not in cfg:
    st.error("DB config missing pass_percent — run: python scripts/generate_demo_data.py")
    st.stop()
pass_pct = float(cfg["pass_percent"])

results = load_df("SELECT * FROM subject_results")
results, allowed = dept_filter(user, results)
placements = load_df("SELECT * FROM placements")
placements, _ = dept_filter(user, placements)
if len(results) == 0 or len(placements) == 0:
    st.warning("Missing results or placements. Run: python scripts/generate_demo_data.py")
    st.stop()

with st.expander("Filters", expanded=False):
    dept = st.selectbox("Department", allowed, index=allowed.index("CSD") if "CSD" in allowed else 0)
f = results[results["department_code"] == dept]
summary = backlog_summary(f, pass_pct, ("department_code",))
row = summary.iloc[0] if len(summary) else None
funnel = placement_funnel_by_department(placements[placements["department_code"] == dept])
joined_pct = float(funnel.iloc[0]["joined_of_eligible_pct"]) if len(funnel) else None

incomplete = row is None or joined_pct is None
incomplete_banner(incomplete, "department has no results or no placement funnel — what-if cannot be calculated.")
if incomplete:
    st.stop()

backlog_students = int(row["studentwise_backlog_students"])
total_students = int(row["students_total"])

st.subheader("Levers (assumptions — editable)")
reduction = st.slider("Reduce backlog students by (%)", 0, 80, 20, step=5)
recovery = st.number_input("Recovery factor: share of cleared backlog students "
                           "assumed to graduate on time", 0.0, 1.0,
                           float(cfg["nirf_recovery_factor"]), step=0.05)
baseline_joined_weight = st.number_input("Proxy weight on on-time graduation "
                                         "(remainder = joined %)", 0.0, 1.0, 0.70, step=0.05)

res = nirf_whatif(backlog_students, total_students, joined_pct, reduction, recovery)
# recompute proxy with the page's graduation weight for transparency
def proxy(on_time):
    return round(baseline_joined_weight * on_time
                 + (1 - baseline_joined_weight) * joined_pct, 2)

kpi_cards([
    {"label": "On-time graduation (baseline)", "value": f"{res['baseline_on_time_pct']:.1f}", "unit": "%",
     "meta": f"of {total_students:,} students in {dept}",
     "hint": "Students with no backlog, divided by all students."},
    {"label": f"On-time after {reduction}% backlog cut", "value": f"{res['new_on_time_pct']:.1f}", "unit": "%",
     "meta": f"+{round(res['new_on_time_pct'] - res['baseline_on_time_pct'], 2)} points vs baseline",
     "hint": "Estimate only; depends on the recovery-factor assumption below."},
    {"label": "Students assumed cleared", "value": f"{res['assumed_cleared_students']:,}", "unit": "students",
     "meta": f"from {backlog_students:,} backlog students",
     "hint": "Backlog students × reduction % × recovery factor."},
    {"label": "Proxy score (after)", "value": f"{proxy(res['new_on_time_pct']):.1f}", "unit": "/ 100",
     "meta": f"before: {proxy(res['baseline_on_time_pct']):.1f} · weighted estimate",
     "hint": "Weighted average of on-time % and joined-of-eligible %; salary and other inputs ignored."},
])

chart = pd.DataFrame([
    ("Proxy before", proxy(res["baseline_on_time_pct"])),
    ("Proxy after (estimate)", proxy(res["new_on_time_pct"])),
], columns=["scenario", "proxy_score_0_100"])
st.plotly_chart(px.bar(chart, x="scenario", y="proxy_score_0_100", range_y=[0, 100],
                       title=f"Simplified Graduation-Outcomes proxy — {dept} (ESTIMATE, DEMO)"),
                use_container_width=True)
st.dataframe(chart, use_container_width=True, hide_index=True)

st.markdown(f"""
**Model assumptions (all shown, none hidden):**
- Baseline on-time % = 100 × (students with no backlog) / total students = `{res['baseline_on_time_pct']}%`
  (backlog students {backlog_students} of {total_students} in {dept}, pass ≥ {pass_pct}%).
- Cleared students = backlog students × {reduction}% × recovery factor {recovery} = `{res['assumed_cleared_students']}`.
- New on-time % = baseline + cleared/total (capped at 100) = `{res['new_on_time_pct']}%`.
- Proxy score = {baseline_joined_weight}×on-time% + {1-baseline_joined_weight}×joined-of-eligible% ({round(joined_pct,2)}%).
- **Ignored:** median salary, higher studies, other NIRF parameters/weights, and any one-year lag.
  Do not quote the proxy as a NIRF rank/score prediction.
""")
how_calculated(
    "See assumptions above. Inputs: student-wise backlog count from subject_results "
    "(pass ≥ config pass_percent) and joined-of-eligible % from placements funnel.",
    "subject_results + placements", "results")
