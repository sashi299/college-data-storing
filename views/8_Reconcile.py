"""Reconcile with faculty sheet — proof against the faculty's existing Excel.

Upload a small .xlsx/.csv with columns [CO or PO, faculty_value].
Shows faculty value vs app value, absolute difference, and status
(match within tolerance / mismatch / missing). For any mismatch it shows
a step trace (per-student % -> count>=target -> direct -> indirect ->
combined -> level -> PO). Values are NEVER auto-adjusted.
Numbers come only from src/attainment.py; settings from the DB config table.
"""
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import (  # noqa: E402
    page_setup, load_df, how_calculated, check_upload, check_embedded_media,
)
from src.attainment import compute_attainment, attainment_trace  # noqa: E402
from src.settings import load_attainment_settings  # noqa: E402
from src.reconcile import reconciliation_table, per_student_comparison, trace_table  # noqa: E402

user = page_setup("Reconcile with Faculty Sheet", "Compare your values with the faculty's own sheet; nothing is auto-adjusted")
if user["role"] == "tpo":
    st.error("TPO role does not have access to reconciliation. Use placements.")
    st.stop()

courses = load_df("SELECT * FROM courses ORDER BY code")
if len(courses) == 0:
    st.warning("No course data yet (incomplete). Import marks first via Data Entry.")
    st.stop()

course_code = st.selectbox(
    "Course", courses["code"].tolist(),
    index=int(courses["code"].tolist().index("CSD301")) if "CSD301" in courses["code"].tolist() else 0)

try:
    settings = load_attainment_settings()
except Exception as e:
    st.error(f"Attainment settings unavailable from DB config table: {e}")
    st.stop()

qm = load_df("SELECT demo_roll, assessment, question_id, marks_obtained, max_marks "
             "FROM question_marks WHERE course_code = ?", (course_code,))
cq = load_df("SELECT assessment, question_id, co_code FROM co_question_map WHERE course_code = ?",
             (course_code,))
cp = load_df("SELECT co_code, po_code, weight FROM co_po_map WHERE course_code = ?", (course_code,))
ind = load_df("SELECT co_code, score_percent FROM indirect_scores WHERE course_code = ?", (course_code,))
if len(cp):
    cp = cp.assign(weight=pd.to_numeric(cp["weight"], errors="coerce")).dropna(subset=["weight"])

config = {k: settings[k] for k in
          ("target_percent", "level3_cutoff", "level2_cutoff", "level1_cutoff",
           "direct_weight", "indirect_weight", "attainment_method",
           "level_inclusivity", "rounding_mode", "rounding_decimals")}
config["settings_status"] = settings.get("settings_status", "")

co_df, po_df, meta = compute_attainment(qm, cq, cp, ind, config)
if meta.get("incomplete"):
    st.warning("App data is incomplete for this course: " + " ".join(meta.get("warnings", [])))

app_values = {}
if len(co_df):
    app_values.update({str(r["co_code"]): float(r["combined_pct"]) for _, r in co_df.iterrows()})
if len(po_df):
    app_values.update({str(r["po_code"]): float(r["attainment_pct"]) for _, r in po_df.iterrows()})

st.subheader("App values (from Attainment Calculator formulas)")
if app_values:
    st.dataframe(pd.DataFrame(sorted(app_values.items()), columns=["code", "app_value"]),
                 use_container_width=True, hide_index=True)
else:
    st.write("No app values yet — incomplete (no marks/mappings for this course).")

st.subheader("Upload faculty sheet")
st.caption("Expected columns: [CO or PO, faculty_value] — e.g. CO1 / 67.67. "
           "Values are only compared; nothing is auto-adjusted.")
faculty_file = st.file_uploader("Faculty sheet (.xlsx or .csv)", type=["xlsx", "csv"], key="faculty_upload")
tolerance = st.number_input("Match tolerance (absolute difference)", min_value=0.0,
                            value=0.01, step=0.001, format="%.3f")

if faculty_file is not None:
    try:
        _up_err = (check_upload(faculty_file.name, faculty_file.size, {"xlsx", "csv"})
                   or check_embedded_media(faculty_file))
        if _up_err:
            raise ValueError(_up_err)
        if faculty_file.name.endswith(".csv"):
            faculty_df = pd.read_csv(faculty_file, dtype=str, keep_default_na=False)
        else:
            faculty_df = pd.read_excel(faculty_file, dtype=str, keep_default_na=False)
        faculty_df.columns = [str(c).strip() for c in faculty_df.columns]
    except Exception as e:
        st.error(f"Could not read faculty sheet: {e}")
        faculty_df = None

    if faculty_df is not None:
        table = reconciliation_table(faculty_df, app_values, tolerance=float(tolerance))
        st.subheader("Side-by-side comparison")
        st.dataframe(table, use_container_width=True, hide_index=True)
        n_match = int((table["status"] == "match").sum()) if len(table) else 0
        n_mismatch = int((table["status"] == "mismatch").sum()) if len(table) else 0
        st.caption(f"Match: {n_match} · Mismatch: {n_mismatch} · "
                   f"Missing/other: {len(table) - n_match - n_mismatch} (tolerance = {tolerance})")

        mismatches = table[table["status"] == "mismatch"]["code"].tolist() if len(table) else []
        faculty_values = {str(r["code"]): r["faculty_value"]
                          for _, r in table.iterrows()} if len(table) else {}
        # Per-student comparison first: it locates the EARLIEST divergent step.
        app_ps = {}
        _trace_all = attainment_trace(qm, cq, cp, ind, config)
        for _co, _info in _trace_all.get("cos", {}).items():
            for _roll, _pct in _info.get("per_student_pct", {}).items():
                if _pct is not None:
                    app_ps[(_roll, _co)] = _pct
        ps_table, first_div = per_student_comparison(app_ps, faculty_df, tolerance=float(tolerance))
        if mismatches:
            st.subheader("Step trace for mismatches")
            st.caption("One row per step, earliest first: per-student % -> students meeting target "
                       "-> direct -> indirect -> combined -> level -> PO. The first divergent step "
                       "is highlighted. Compare with the faculty sheet there; never adjust values.")
            for code in mismatches:
                with st.expander(f"🔍 Trace: {code}", expanded=True):
                    if code in _trace_all.get("cos", {}) or code in _trace_all.get("pos", {}):
                        _fv = faculty_values.get(str(code))
                        try:
                            _fv = float(_fv) if _fv is not None else None
                        except (TypeError, ValueError):
                            _fv = None
                        _tt, _first_step = trace_table(
                            _trace_all, code, faculty_value=_fv,
                            tolerance=float(tolerance), per_student_divergent=first_div)
                        if _first_step is not None:
                            def _hl_step(row, _fs=_first_step):
                                return (["background-color: #ffd6d6"] * len(row)
                                        if int(row["step_no"]) == int(_fs) else [""] * len(row))
                            _tcols = {"app_value": st.column_config.TextColumn("App value", width="large"),
                                      "note": st.column_config.TextColumn("Note", width="large")}
                            try:
                                st.dataframe(_tt.style.apply(_hl_step, axis=1),
                                             use_container_width=True, hide_index=True, key=f"trace_{code}",
                                             column_config=_tcols)
                            except Exception:
                                st.dataframe(_tt, use_container_width=True, hide_index=True,
                                             key=f"trace_{code}", column_config=_tcols)
                            _step_name = str(_tt.loc[_tt["step_no"] == _first_step, "step"].iloc[0]) \
                                if len(_tt) else "?"
                            st.error(f"First divergent step for {code}: step {_first_step} · {_step_name} "
                                     "(highlighted above). Check the faculty sheet at this step first; "
                                     "do not adjust values.")
                        else:
                            st.dataframe(_tt, use_container_width=True, hide_index=True,
                                         key=f"trace_{code}",
                                         column_config={"app_value": st.column_config.TextColumn("App value", width="large"),
                                                        "note": st.column_config.TextColumn("Note", width="large")})
                            st.caption(f"No divergent step located for {code} within tolerance "
                                       f"{tolerance} — earlier steps matched or had no faculty values.")
                        _raw = (_trace_all["cos"].get(code) if code in _trace_all.get("cos", {})
                                else _trace_all["pos"].get(code, {}))
                        _dc1, _dc2 = st.columns(2)
                        _dc1.download_button(
                            f"⬇ Step trace for {code} (CSV table)", data=_tt.to_csv(index=False).encode(),
                            file_name=f"trace_{code}.csv", mime="text/csv", key=f"trace_csv_{code}")
                        import json as _json
                        _dc2.download_button(
                            f"⬇ Raw trace data for {code} (JSON)", data=_json.dumps(_raw, indent=2).encode(),
                            file_name=f"trace_{code}.json", mime="application/json",
                            key=f"trace_json_{code}")
                    else:
                        st.write("No trace available for this code (incomplete data).")
        if len(ps_table):
            st.subheader("Per-student CO% comparison (earliest step)")
            st.caption("If the faculty sheet has roll + CO + percent columns, divergence is located "
                       "at the first (per-student) step of the chain. First divergent row highlighted.")
            if first_div is not None:
                def _hl(row, _fd=first_div):
                    hit = (str(row["roll"]) == str(_fd["roll"]) and str(row["co_code"]) == str(_fd["co_code"])
                           and str(row["status"]) == "mismatch")
                    return ["background-color: #ffd6d6"] * len(row) if hit else [""] * len(row)
                try:
                    st.dataframe(ps_table.style.apply(_hl, axis=1), use_container_width=True, hide_index=True)
                except Exception:
                    st.dataframe(ps_table, use_container_width=True, hide_index=True)
                st.error(f"First divergent step: roll {first_div['roll']}, {first_div['co_code']} — "
                         f"faculty {first_div['faculty_pct']} vs app {first_div['app_pct']} "
                         f"(abs diff {first_div['abs_diff']}). Check that student's mapped marks first; "
                         "do not adjust values.")
            else:
                st.dataframe(ps_table, use_container_width=True, hide_index=True)
                st.success("All comparable per-student CO% values match within tolerance.")
        if mismatches == [] and first_div is not None:
            st.warning("CO/PO final values match within tolerance, but per-student CO% values diverge "
                       "— see the first divergent step above. The match above covers final CO/PO codes only.")
        elif mismatches == [] and len(table):
            st.success("All comparable values match within tolerance. Differences (if any) are definitions, "
                       "not rounding tweaks — check the trace/settings, never edit expected values to pass.")

how_calculated(
    "app_value: CO combined_pct (direct+indirect, DB settings) and PO attainment_pct from "
    "src/attainment.py; abs_diff = |app_value - faculty_value|; match iff abs_diff <= tolerance. "
    "Settings: " + str(config),
    "question_marks + co_question_map + co_po_map + indirect_scores (+ uploaded faculty sheet)",
    "question_marks")
