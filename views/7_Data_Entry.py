"""Data Entry — Excel template + workbook import, paste grid, upload. No OCR.

Workbook template has sheets: Marks, CO_Question_Map, CO_PO_Map,
Indirect_Scores, Settings (read-only echo of DB config).
Import validates with existing rules (duplicates, missing values,
invalid codes, marks > max) and row-numbered errors; errors block saving.
"""
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ui_utils import (  # noqa: E402
    page_setup, load_df, show_time_log, check_upload, check_embedded_media,
)
from src.validation import parse_pasted_excel, validate_marks  # noqa: E402
from src.db import (  # noqa: E402
    get_connection, current_mode, resolve_db_path, write_audit,
    export_all_tables_xlsx_bytes, clear_all_data_tables,
)
from src.settings import load_attainment_settings  # noqa: E402
from src.excel_import import (  # noqa: E402
    build_template_bytes, parse_workbook, validate_workbook, import_workbook_to_db,
)

user = page_setup("Data Entry", "Template, paste or upload — every row validated before anything is saved")
allowed_roles = ("hod", "director_iqac") if current_mode() == "pilot" else ("hod", "exam_cell")
if user["role"] not in allowed_roles:
    st.error("Only HoD / Exam Cell (demo) or HoD / IQAC (pilot) roles may enter data here.")
    st.stop()

courses_df = load_df("SELECT code FROM courses ORDER BY code")
course_codes = courses_df["code"].tolist() if len(courses_df) else []
if course_codes:
    course_code = st.selectbox("Course code (pilot scope: CSE-DS)", course_codes,
                                index=course_codes.index("CSD301") if "CSD301" in course_codes else 0)
else:
    course_code = st.text_input("Course code (no courses in DB yet — type the pilot course code)",
                                value="").strip()

show_time_log("entry", course_code or None, user)

# ---------------- Excel template + workbook import ----------------
st.subheader("1 · Excel template + workbook import (fastest for faculty)")
try:
    _settings = load_attainment_settings()
except Exception as e:
    _settings = {}
    st.warning(f"Settings could not be loaded from DB config ({e}). Template Settings sheet will be blank.")
st.download_button(
    "⬇ Download template (.xlsx)",
    data=build_template_bytes(_settings, course_code),
    file_name="aitam_attainment_template.xlsx",
    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
st.caption("Sheets: Marks · CO_Question_Map · CO_PO_Map · Indirect_Scores · Settings (read-only echo). "
           "Fill Marks/maps/indirect, keep the Settings sheet as-is, then import the same workbook below.")

wb_file = st.file_uploader("Import completed template workbook (.xlsx)", type=["xlsx"], key="wb_upload")
if wb_file is not None:
    try:
        _up_err = check_upload(wb_file.name, wb_file.size, {"xlsx"})
        if _up_err:
            raise ValueError(_up_err)
        sheets = parse_workbook(wb_file.getvalue())
    except Exception as e:
        st.error(f"Could not read workbook: {e}")
        sheets = None
    if sheets is not None:
        valid_codes = course_codes or None
        # a newly typed pilot course is allowed (import registers it)
        errors = validate_workbook(sheets, valid_course_codes=valid_codes)
        # if the typed course is new, re-check allowing it explicitly
        if errors and course_code and any("invalid course_code" in e for e in errors):
            errors2 = validate_workbook(sheets, valid_course_codes=set(course_codes) | {course_code})
            errors = errors2
        st.write("Sheets found:", ", ".join(sheets.keys()))
        if "Marks" in sheets and len(sheets["Marks"]):
            st.dataframe(sheets["Marks"].head(20), use_container_width=True)
        if errors:
            st.error("❌ Workbook validation failed — nothing saved. Fix these rows:")
            for e in errors:
                st.markdown(f"- {e}")
        else:
            st.success("✅ Workbook validation passed for all sheets.")
            if st.checkbox("Replace marks/maps for the included course(s) in the local DB", value=False):
                if st.button("Import workbook", type="primary"):
                    conn = get_connection()
                    try:
                        counts = import_workbook_to_db(conn, sheets, user["username"], wb_file.name)
                        st.success(f"Imported: {counts}. Audit row written. "
                                   "Open Attainment Calculator to verify, then Reconcile.")
                    except Exception as e:
                        st.error(f"Import failed (rolled back): {e}")
                    finally:
                        conn.close()

# ---------------- Paste / single-sheet upload (existing flow) ----------------
st.subheader("2 · Paste from Excel or single-sheet upload")
subjects = load_df("SELECT DISTINCT subject_code FROM subject_results ORDER BY subject_code")
valid_subjects = subjects["subject_code"].tolist()
if valid_subjects:
    st.caption(f"Valid subject codes in DB: {', '.join(valid_subjects[:20])}"
               + (" …" if len(valid_subjects) > 20 else ""))

mode = st.radio("Input mode", ["Paste from Excel (plain text box)", "Upload Excel/CSV file"])
if mode.startswith("Paste"):
    st.markdown(
        "Copy cells from Excel including the header row, then paste below.\n\n"
        "**This is a plain text box, not a cell grid:** there is no cell-by-cell "
        "editing, Tab does not move between cells (it moves to the next field/button), "
        "and there is no roll-number autofill — paste complete tab-separated rows "
        "including the header row.\n\n"
        "Expected RESULTS columns: `demo_roll, department_code, batch, academic_year, "
        "semester, subject_code, subject_name, marks_obtained, max_marks`")
    text = st.text_area("Paste Excel cells here (plain text box)", height=180,
                        placeholder="demo_roll\tsubject_code\tmarks_obtained\tmax_marks\nDEMO-CSD-001\tCSD101\t72\t100")
    if st.button("Preview pasted data"):
        st.session_state["entry_df"] = parse_pasted_excel(text)
        st.session_state["entry_kind"] = "paste"
else:
    uploaded = st.file_uploader("Upload .xlsx or .csv", type=["xlsx", "csv"], key="single_upload")
    if uploaded is not None:
        try:
            import pandas as pd
            _up_err = (check_upload(uploaded.name, uploaded.size, {"xlsx", "csv"})
                       or check_embedded_media(uploaded))
            if _up_err:
                raise ValueError(_up_err)
            df_in = (pd.read_csv(uploaded, dtype=str, keep_default_na=False)
                     if uploaded.name.endswith(".csv")
                     else pd.read_excel(uploaded, dtype=str, keep_default_na=False))
            st.session_state["entry_df"] = df_in
            st.session_state["entry_kind"] = "upload"
        except Exception as e:
            st.error(f"Could not read file: {e}")

df = st.session_state.get("entry_df")
if df is not None and len(df):
    st.subheader("Preview (first 20 rows)")
    st.dataframe(df.head(20), use_container_width=True)
    st.caption(f"{len(df)} row(s) received.")

    is_questionwise = "question_id" in df.columns
    if is_questionwise:
        grain = ("demo_roll", "assessment", "question_id")
        subj_col = "course_code" if "course_code" in df.columns else "subject_code"
        valid_codes = course_codes or None
    else:
        grain = ("demo_roll", "subject_code")
        subj_col = "subject_code"
        valid_codes = valid_subjects or None

    clean, errors, complete = validate_marks(
        df, valid_subject_codes=valid_codes, grain_cols=grain,
        subject_col=subj_col if subj_col in df.columns else "subject_code")

    if errors:
        st.error("❌ Validation failed — nothing saved. Fix these (dataset = incomplete):")
        for e in errors:
            st.markdown(f"- {e}")
    else:
        st.success("✅ Validation passed: no duplicates, no missing values, "
                   "valid subject codes, marks within max.")
        if st.checkbox("Save validated rows to the local DB", value=False):
            if st.button("Save validated rows", type="primary"):
                conn = get_connection()
                try:
                    if is_questionwise:
                        rows = clean[["demo_roll", "course_code", "assessment", "question_id",
                                        "marks_obtained", "max_marks"]].values.tolist()
                        conn.executemany(
                            "INSERT INTO question_marks (demo_roll, course_code, assessment,"
                            " question_id, marks_obtained, max_marks) VALUES (?,?,?,?,?,?)", rows)
                        dataset = "question_marks"
                    else:
                        rows = clean[["demo_roll", "department_code", "batch", "academic_year",
                                       "semester", "subject_code", "subject_name",
                                       "marks_obtained", "max_marks"]].values.tolist()
                        conn.executemany(
                            "INSERT INTO subject_results (demo_roll, department_code, batch,"
                            " academic_year, semester, subject_code, subject_name,"
                            " marks_obtained, max_marks) VALUES (?,?,?,?,?,?,?,?,?)", rows)
                        dataset = "results"
                    conn.execute(
                        "INSERT INTO uploads_audit (source_file, dataset, uploaded_by,"
                        " uploaded_at, row_count, status) VALUES (?,?,?,?,?,?)",
                        (f"manual_entry_{st.session_state.get('entry_kind','paste')}",
                         dataset, user["username"],
                         __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"),
                         len(rows), "ok"))
                    conn.commit()
                    write_audit(conn, user["username"], "import_rows", dataset,
                                f"{len(rows)} rows via {st.session_state.get('entry_kind','paste')}")
                    st.success(f"Saved {len(rows)} row(s) + audit record.")
                except Exception as e:
                    conn.rollback()
                    st.error(f"Save failed (rolled back): {e}")
                finally:
                    conn.close()

# ---------------- Exam-cell results import ----------------
st.subheader("3 · Exam-cell results import (mapping-based)")
st.caption("Import a results export (roll, subject code, semester, marks, batch…). "
           "Map the columns, pseudonymize rolls (default ON), validate, then save. "
           "Backlog/pass % definitions are selectable on pages 1–2 (DB config).")
res_file = st.file_uploader("Results export (.xlsx/.csv)", type=["xlsx", "csv"], key="results_upload")
if res_file is not None:
    _rerr = check_upload(res_file.name, res_file.size, {"xlsx", "csv"}) or check_embedded_media(res_file)
    if _rerr:
        st.error(_rerr)
    else:
        try:
            import pandas as _pd

            _rdf = (_pd.read_csv(res_file, dtype=str, keep_default_na=False)
                    if res_file.name.endswith(".csv")
                    else _pd.read_excel(res_file, dtype=str, keep_default_na=False))
            _rdf.columns = [str(c).strip() for c in _rdf.columns]
            from src.results_import import FIELDS as _RFIELDS, auto_results_mapping, normalize_results

            _rguess = auto_results_mapping(_rdf)
            _ropts = [""] + list(_rdf.columns)
            _rmap = {}
            _rc1, _rc2 = st.columns(2)
            for _i, _f in enumerate(_RFIELDS):
                _want = _rguess.get(_f, "")
                _idx = _ropts.index(_want) if _want in _ropts else 0
                with (_rc1 if _i % 2 == 0 else _rc2):
                    _rmap[_f] = st.selectbox(_f, _ropts, index=_idx, key=f"res_map_{_f}")
            _rpseudo = st.checkbox("Pseudonymize roll numbers", value=True, key="res_pseudo")
            _rdept = st.text_input("Default department code", value="CSD", key="res_dept")
            _norm = normalize_results(_rdf, _rmap, pseudonymize=_rpseudo,
                                      department_default=_rdept or "CSD")
            st.dataframe(_norm.head(20), use_container_width=True)
            st.caption(f"{len(_norm)} normalized result row(s).")
            if st.button("Validate + import results", type="primary", key="import_results_btn"):
                _clean_r, _errs_r, _comp_r = validate_marks(
                    _norm, valid_subject_codes=(valid_subjects or None),
                    grain_cols=("demo_roll", "academic_year", "semester", "subject_code"),
                    subject_col="subject_code",
                    required_cols=["demo_roll", "subject_code", "semester",
                                   "marks_obtained", "max_marks"])
                if _clean_r is None or _errs_r:
                    st.error("Results validation failed — nothing saved:")
                    for _e in (_errs_r or ["no valid rows"]):
                        st.markdown(f"- {_e}")
                else:
                    _conn_r = get_connection()
                    try:
                        _rows_r = _clean_r[["demo_roll", "department_code", "batch", "academic_year",
                                             "semester", "subject_code", "subject_name",
                                             "marks_obtained", "max_marks"]].values.tolist()
                        _conn_r.executemany(
                            "INSERT INTO subject_results (demo_roll, department_code, batch, academic_year, "
                            "semester, subject_code, subject_name, marks_obtained, max_marks) "
                            "VALUES (?,?,?,?,?,?,?,?,?)", _rows_r)
                        write_audit(_conn_r, user["username"], "import_results", "subject_results",
                                    f"{len(_rows_r)} rows via {res_file.name}")
                        _conn_r.commit()
                        st.success(f"Imported {len(_rows_r)} result row(s). Pages 1–2 now use the active definitions.")
                    except Exception as _ex:
                        _conn_r.rollback()
                        st.error(f"Results import failed (rolled back): {_ex}")
                    finally:
                        _conn_r.close()
        except Exception as _ex:
            st.error(f"Could not process results file: {_ex}")

# ---------------- Pilot data safety (pilot mode only) ----------------
st.subheader("4 · Pilot data safety (pilot mode only)")
if current_mode() == "pilot":
    import shutil
    from datetime import datetime as _dt

    _stamp = _dt.now().strftime("%Y%m%d_%H%M%S")

    def _audit_backup_export():
        try:
            _c = get_connection()
            try:
                write_audit(_c, user["username"], "export_backup_xlsx", "pilot", _stamp)
            finally:
                _c.close()
        except Exception:
            pass

    _conn = get_connection()
    try:
        _all_xlsx = export_all_tables_xlsx_bytes(_conn)
    finally:
        _conn.close()
    st.download_button("⬇ Backup: export all tables (.xlsx)",
                       data=_all_xlsx, file_name=f"pilot_tables_{_stamp}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       on_click=_audit_backup_export)

    if st.button("Create timestamped copy of pilot.db"):
        _src = resolve_db_path()
        _dest_dir = ROOT / "data" / "backups"
        _dest_dir.mkdir(parents=True, exist_ok=True)
        _dest = _dest_dir / f"pilot_{_stamp}.db"
        shutil.copy2(_src, _dest)
        _c = get_connection()
        try:
            write_audit(_c, user["username"], "backup_pilot_db", "pilot", str(_dest))
        finally:
            _c.close()
        st.success(f"Timestamped DB copy saved: {_dest} (git-ignored location; delete it when no longer needed).")

    st.warning("Delete all pilot data clears every data table (config + audit log survive, "
               "so this deletion itself stays on record). Backup copies under data/backups/ are NOT deleted.")
    _phrase = st.text_input("Type DELETE PILOT DATA to enable deletion", key="pilot_delete_phrase")
    if st.button("Delete all pilot data", disabled=(_phrase.strip() != "DELETE PILOT DATA")):
        _c = get_connection()
        try:
            _cleared = clear_all_data_tables(_c)
            write_audit(_c, user["username"], "delete_pilot_data", "pilot", ", ".join(_cleared))
        finally:
            _c.close()
        st.success(f"Pilot data deleted from: {', '.join(_cleared)}. Audit entry written.")
        st.rerun()
else:
    st.caption("Backup / delete controls appear in pilot mode only (APP_MODE=pilot). "
               "See docs/pilot-runbook.md.")
