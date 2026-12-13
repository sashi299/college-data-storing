"""Task C — Attainment Calculator pilot (one course, CSE-DS).

Numbers come only from src/attainment.py. Settings (target, cutoffs,
weights, method, rounding) have ONE source of truth: the DB config table,
loaded/saved via src/settings.py. No hardcoded defaults in this page.
"""
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import page_setup, load_df, how_calculated, show_time_log, kpi_cards  # noqa: E402
from src.attainment import compute_attainment  # noqa: E402
from src.report import build_report_excel_bytes, build_report_pdf_bytes  # noqa: E402
from src.report_config import TITLE_BLOCK_FIELDS  # noqa: E402
from src.db import get_config, get_connection, write_audit  # noqa: E402
from src.settings import (  # noqa: E402
    ALLOWED_METHODS, ALLOWED_ROUNDING_MODES, ALLOWED_INCLUSIVITY, ATTAINMENT_KEYS, get_settings_version,
    STATUS_EDITED_IN_DEMO, STATUS_IQAC_CONFIRMED,
    load_attainment_settings, save_attainment_settings, save_report_template,
    settings_status_label, validate_attainment_settings,
)

user = page_setup("Attainment Calculator", "One pilot course: question marks → CO attainment → PO/PSO, with every setting traceable")
if user["role"] == "tpo":
    st.error("TPO role does not have access to attainment. Use placements.")
    st.stop()

# --- Single source of truth: DB config table (loaded, never hardcoded here) ---
try:
    db_settings = load_attainment_settings()
except Exception as e:
    st.error(f"Attainment settings unavailable from DB config table: {e}")
    st.warning("Run: python scripts/generate_demo_data.py — there is intentionally no fallback default.")
    st.stop()

if db_settings.get("settings_status") == STATUS_IQAC_CONFIRMED:
    st.success(settings_status_label(db_settings))
else:
    st.warning(f"⚠️ **{settings_status_label(db_settings)}** — values below come from the DB "
               "config table demo seed. They become confirmed only when IQAC confirms "
               "them (tick the confirmation box in Settings when saving, and record it in "
               "docs/definitions-to-lock.md).")

with st.expander("⚙️ Attainment Settings — edit + save to DB config table", expanded=False):
    st.caption("Calculation uses the **saved DB values**. Edit here and click "
               "**Save settings to DB** to persist (then the page reloads with them). "
               "NBA settings differ by institution — none of these are assumed.")
    sc1, sc2, sc3 = st.columns(3)
    with sc1:
        s_target = st.number_input("Target % (student meets CO)", 0.0, 100.0,
                                   value=float(db_settings["target_percent"]), step=1.0, key="set_target")
        s_method = st.selectbox("Direct method", list(ALLOWED_METHODS),
                                index=list(ALLOWED_METHODS).index(db_settings["attainment_method"]),
                                key="set_method",
                                help="pct_students_meet_target vs class average score")
        s_inclusivity = st.selectbox(
            "Level cutoff inclusivity", list(ALLOWED_INCLUSIVITY),
            index=list(ALLOWED_INCLUSIVITY).index(db_settings.get("level_inclusivity", "ge")),
            format_func=lambda v: ">= cutoff counts (>=)" if v == "ge" else "> cutoff must exceed (>)",
            key="set_inclusivity",
            help="Does a value exactly at the cutoff earn that level? ge = yes, gt = no.")
    with sc2:
        s_l3 = st.number_input("Level 3 cutoff (>=)", 0.0, 100.0,
                               value=float(db_settings["level3_cutoff"]), step=1.0, key="set_l3")
        s_l2 = st.number_input("Level 2 cutoff (>=)", 0.0, 100.0,
                               value=float(db_settings["level2_cutoff"]), step=1.0, key="set_l2")
        s_l1 = st.number_input("Level 1 cutoff (>=)", 0.0, 100.0,
                               value=float(db_settings["level1_cutoff"]), step=1.0, key="set_l1")
    with sc3:
        s_wd = st.number_input("Direct weight", 0.0, 100.0,
                               value=float(db_settings["direct_weight"]), step=5.0, key="set_wd")
        s_wi = st.number_input("Indirect weight", 0.0, 100.0,
                               value=float(db_settings["indirect_weight"]), step=5.0, key="set_wi")
    s_rounding_mode = st.selectbox(
        "Rounding rule", list(ALLOWED_ROUNDING_MODES),
        index=list(ALLOWED_ROUNDING_MODES).index(db_settings["rounding_mode"]),
        format_func=lambda m: ("Round only at final display (default)" if m == "final_only"
                               else "Round at every stage"),
        key="set_rounding_mode",
        help="final_only: full precision through direct/combined/PO, round only displayed "
             "values. every_stage: round direct/indirect/combined before the next step.")
    s_rounding_decimals = st.number_input("Rounding decimals", 0, 6,
                                          value=int(db_settings["rounding_decimals"]), step=1,
                                          key="set_rounding_decimals")
    st.markdown("**Report title block** (saved to DB config; used in Excel/PDF exports)")
    _rt_cfg = get_config()
    _rt_values = {}
    _rt_cols = st.columns(len(TITLE_BLOCK_FIELDS))
    for _col, (_key, _label) in zip(_rt_cols, TITLE_BLOCK_FIELDS):
        with _col:
            _rt_values[_key] = st.text_input(_label, value=str(_rt_cfg.get(_key, "") or ""),
                                             key=f"report_{_key}")
    if st.button("Save report template to DB config", key="save_report_template"):
        save_report_template(_rt_values, actor=user["username"])
        st.success("Report title block saved to DB config.")
    s_source = st.text_input(
        "Source for these values (stored per-field in settings history)",
        placeholder="e.g. faculty sheet: CSD301.xlsx / IQAC email 2026-06-01 / demo default",
        key="set_source",
        help="Where did target/cutoffs/weights/rounding come from? Leave blank = 'not stated'.")
    s_iqac_confirmed = st.checkbox(
        "These values have been confirmed by IQAC (record name/date in docs/definitions-to-lock.md)",
        value=(db_settings.get("settings_status") == STATUS_IQAC_CONFIRMED), key="set_iqac_confirmed")
    if st.button("Save settings to DB config", key="save_settings"):
        candidate = {"target_percent": s_target, "level3_cutoff": s_l3, "level2_cutoff": s_l2,
                     "level1_cutoff": s_l1, "direct_weight": s_wd, "indirect_weight": s_wi,
                     "attainment_method": s_method, "rounding_mode": s_rounding_mode,
                     "rounding_decimals": s_rounding_decimals, "level_inclusivity": s_inclusivity}
        errs = validate_attainment_settings(candidate)
        if errs:
            st.error("Not saved: " + " ".join(errs))
        else:
            status = STATUS_IQAC_CONFIRMED if s_iqac_confirmed else STATUS_EDITED_IN_DEMO
            _when = pd.Timestamp.now().isoformat(timespec="seconds")
            _meta = {k: {"source": s_source or "not stated", "confirmed": bool(s_iqac_confirmed),
                         "by": user["username"], "when": _when} for k in candidate}
            save_attainment_settings(candidate, status, actor=user["username"], meta=_meta)
            st.success("Settings saved to DB config table. Reloading with saved values…")
            st.rerun()

# Calculation config = saved DB values (single source of truth)
config = {k: db_settings[k] for k in ATTAINMENT_KEYS}
config["settings_status"] = db_settings.get("settings_status", "")

courses = load_df("SELECT * FROM courses ORDER BY code")
if len(courses) == 0:
    st.warning("No course data. Run:  python scripts/generate_demo_data.py")
    st.stop()

course_code = st.selectbox(
    "Course (pilot scope: CSE-DS only)",
    courses["code"].tolist(),
    index=int(courses["code"].tolist().index("CSD301")) if "CSD301" in courses["code"].tolist() else 0)

show_time_log("report", course_code, user)

qm = load_df("SELECT demo_roll, assessment, question_id, marks_obtained, max_marks "
             "FROM question_marks WHERE course_code = ?", (course_code,))
cq = load_df("SELECT assessment, question_id, co_code FROM co_question_map WHERE course_code = ?",
             (course_code,))
cp = load_df("SELECT co_code, po_code, weight FROM co_po_map WHERE course_code = ?", (course_code,))
ind = load_df("SELECT co_code, score_percent FROM indirect_scores WHERE course_code = ?", (course_code,))

st.subheader("CO → Question mapping (editable — Tab through cells, paste from Excel)")
co_options = [f"CO{i}" for i in range(1, 8)]
edited_cq = st.data_editor(
    cq, num_rows="dynamic", key=f"cq_{course_code}", use_container_width=True,
    column_config={
        "co_code": st.column_config.SelectboxColumn("CO", options=co_options),
        "assessment": st.column_config.SelectboxColumn(
            "Assessment", options=["mid1", "mid2", "assignment", "external"]),
    })

st.subheader("CO → PO/PSO mapping (editable, weight 1–3)")
po_options = [f"PO{i}" for i in range(1, 13)] + ["PSO1", "PSO2", "PSO3"]
edited_cp = st.data_editor(
    cp, num_rows="dynamic", key=f"cp_{course_code}", use_container_width=True,
    column_config={
        "co_code": st.column_config.SelectboxColumn("CO", options=co_options),
        "po_code": st.column_config.SelectboxColumn("PO/PSO", options=po_options),
        "weight": st.column_config.NumberColumn("Weight", min_value=0, max_value=3, step=1),
    })

# Clean mappings computed on EVERY run: the export section below uses
# cp_clean also on reruns where the result is restored from session_state.
cq_clean = edited_cq.dropna(subset=["assessment", "question_id", "co_code"])
cp_clean = edited_cp.dropna(subset=["co_code", "po_code", "weight"])

if st.button("Calculate attainment", type="primary"):
    co_df, po_df, meta = compute_attainment(qm, cq_clean, cp_clean, ind, config)
    st.session_state["attainment_result"] = (co_df, po_df, meta, course_code)

result = st.session_state.get("attainment_result")
if result:
    co_df, po_df, meta, rcourse = result
    if meta["incomplete"]:
        st.warning("⚠️ **Incomplete:** " + " ".join(meta["warnings"])
                   + " Numbers below exclude missing parts — they are not estimates.")
    else:
        st.success("Calculation complete (deterministic, from edited mappings above).")

    _weak_n = int(co_df["is_weak"].sum()) if len(co_df) and "is_weak" in co_df.columns else 0
    _mean_combined = (float(co_df["combined_pct"].mean()) if len(co_df) else None)
    kpi_cards([
        {"label": "COs assessed", "value": f"{len(co_df):,}", "unit": "COs",
         "meta": f"course {rcourse} · current mappings",
         "hint": "Each CO uses the mapped questions and indirect survey score."},
        {"label": "Weak COs", "value": f"{_weak_n:,}", "unit": "COs",
         "meta": (f"of {len(co_df):,} COs · {100.0 * _weak_n / len(co_df):.1f}%"
                  if len(co_df) else "no COs"),
         "hint": "Below the Level-2 cutoff; a suggested action is listed, not applied automatically."},
        {"label": "Mean combined attainment", "value": (f"{_mean_combined:.1f}" if _mean_combined is not None else "—"),
         "unit": "%", "meta": "average across COs in this course",
         "hint": "Direct and indirect weighted by the saved settings, then rounded per the configured rule."},
        {"label": "PO / PSO mapped", "value": f"{len(po_df):,}", "unit": "outcomes",
         "meta": f"from {len(cp_clean):,} CO→PO weight rows",
         "hint": "Weighted roll-up of CO attainment; no NCAAA/NBA claim is made."},
    ])

    if len(co_df):
        st.subheader("CO attainment")
        st.dataframe(co_df, use_container_width=True, hide_index=True)
        chart_df = co_df.melt(id_vars="co_code", value_vars=["direct_pct", "indirect_pct", "combined_pct"],
                              var_name="measure", value_name="percent")
        st.plotly_chart(px.bar(chart_df, x="co_code", y="percent", color="measure",
                               barmode="group", title=f"CO attainment % — {rcourse} (DEMO)"),
                        use_container_width=True)
        how_calculated(
            "score_pct(student,CO)=100*Σmarks/Σmax for mapped questions; "
            "direct = % students ≥ target (or class average, per DB settings); "
            "combined = (w_dir·direct + w_ind·indirect)/(w_dir+w_ind), "
            "renormalised to direct-only if indirect is missing (flagged). "
            f"Rounding: {config['rounding_mode']} ({config['rounding_decimals']} dp); "
            f"settings_status={config.get('settings_status','')}.",
            "question_marks + co_question_map + indirect_scores (+ DB config table for settings)",
            "question_marks")

        weak = co_df[co_df["is_weak"]]
        st.subheader("Weak COs — suggested actions (rule-based text, not LLM)")
        if len(weak):
            for _, r in weak.iterrows():
                st.markdown(f"- **{r['co_code']}** (combined {r['combined_pct']}%, level {r['combined_level']}): "
                            f"{r['suggested_action']}")
        else:
            st.write("No weak COs at the current Level-2 cutoff.")

        # per-student CO scores for inspection (HoD/Exam only detail)
        merged = qm.merge(edited_cq, on=["assessment", "question_id"], how="inner")
        if len(merged):
            agg = (merged.groupby(["demo_roll", "co_code"], as_index=False)
                   .agg(marks_sum=("marks_obtained", "sum"), max_sum=("max_marks", "sum")))
            agg["score_pct"] = [100 * m / mx if mx else None
                                for m, mx in zip(agg["marks_sum"], agg["max_sum"])]
            piv = agg.pivot(index="demo_roll", columns="co_code", values="score_pct").round(1).reset_index()
            st.subheader("Per-student CO score % (DEMO rolls)")
            st.dataframe(piv, use_container_width=True, hide_index=True)

    if len(po_df):
        st.subheader("PO / PSO attainment")
        st.dataframe(po_df, use_container_width=True, hide_index=True)
        st.plotly_chart(px.bar(po_df, x="po_code", y="attainment_pct",
                               title=f"PO/PSO attainment % — {rcourse} (DEMO)"),
                        use_container_width=True)
        how_calculated(
            "po_pct = Σ(weight(CO→PO)·combined_pct(CO)) / Σweight over mapped COs; "
            "level from the same configurable cutoffs.",
            "co_po_map + computed CO attainment", "question_marks")

    st.subheader("Export report")
    st.caption("Template-configurable NBA-style report (title block from DB config). "
               "Format to be aligned with AITAM IQAC template — not claimed as the official NBA format.")
    _tblock = get_config()
    _sv = get_settings_version()
    meta["settings_version"] = f"v{_sv['version']} (hash {_sv['hash']})"
    _crow = courses[courses["code"] == rcourse] if "code" in courses.columns else courses.iloc[0:0]
    _cs = _crow.iloc[0] if len(_crow) else {}
    _cname = str(_cs.get("name", "") if hasattr(_cs, "get") else "")
    _cyear = str(_cs.get("academic_year", "") if hasattr(_cs, "get") else "")
    _csem = str(_cs.get("semester", "") if hasattr(_cs, "get") else "")

    def _audit_export(kind=None):
        try:
            _conn = get_connection()
            try:
                write_audit(_conn, user["username"], "export_report", "attainment", f"{kind}:{rcourse}")
            finally:
                _conn.close()
        except Exception:
            pass

    col_a, col_b = st.columns(2)
    with col_a:
        st.download_button("⬇ Excel report",
                           data=build_report_excel_bytes(co_df, po_df, cp_clean, meta, _tblock,
                                                         rcourse, _cname, _cyear, _csem),
                           file_name=f"attainment_{rcourse}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           on_click=_audit_export, args=("excel",))
    with col_b:
        st.download_button("⬇ PDF report",
                           data=build_report_pdf_bytes(co_df, po_df, cp_clean, meta, _tblock,
                                                       rcourse, _cname, _cyear, _csem),
                           file_name=f"attainment_{rcourse}.pdf", mime="application/pdf",
                           on_click=_audit_export, args=("pdf",))
else:
    st.info("Edit mappings if needed, adjust/save settings in the Settings section above, "
            "then click **Calculate attainment**.")
