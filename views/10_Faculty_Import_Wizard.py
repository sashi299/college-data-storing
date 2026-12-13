"""Faculty-sheet import wizard: upload the faculty's existing CO-PO Excel
(any layout), map columns, import marks/maps (pseudonymized by default),
save/load named mapping profiles, and build a known-answer fixture from
the faculty's own final values (stored verbatim, never recomputed).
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
from src.db import get_connection, write_audit  # noqa: E402
from src.settings import load_attainment_settings  # noqa: E402
from src.validation import validate_marks  # noqa: E402
from src.faculty_import import (  # noqa: E402
    FIELDS, auto_mapping, build_fixture_dict, load_mapping_profiles,
    mapping_from_session, normalize_marks, save_fixture, save_mapping_profile,
    session_key,
)

user = page_setup("Faculty Import Wizard", "Bring an existing faculty Excel sheet as-is; map columns, pseudonymize, verify")
if user["role"] not in ("hod", "exam_cell", "director_iqac"):
    st.error("Import Wizard is for HoD / Exam Cell / IQAC roles only.")
    st.stop()

course_code = st.text_input("Course code (e.g. CSD301)", value="CSD301").strip()
pseudonymize = st.checkbox("Pseudonymize roll numbers (salted hash, default ON)", value=True,
                           help="Real roll numbers are replaced by PS- hashes at import. "
                                "The mapping is never written to disk.")

faculty_file = st.file_uploader("Faculty CO-PO Excel/CSV (any layout)", type=["xlsx", "csv"],
                                key="faculty_wizard_upload")
sheet_name = None
raw_df = None
if faculty_file is not None:
    _err = check_upload(faculty_file.name, faculty_file.size, {"xlsx", "csv"}) or check_embedded_media(faculty_file)
    if _err:
        st.error(_err)
    else:
        try:
            if faculty_file.name.endswith(".csv"):
                raw_df = pd.read_csv(faculty_file, dtype=str, keep_default_na=False)
            else:
                sheets_all = pd.read_excel(faculty_file, sheet_name=None, dtype=str,
                                           keep_default_na=False)
                sheet_name = st.selectbox("Sheet", list(sheets_all.keys()))
                raw_df = sheets_all[sheet_name]
            raw_df = raw_df.copy()
            raw_df.columns = [str(c).strip() for c in raw_df.columns]
        except Exception as e:
            st.error(f"Could not read file: {e}")
            raw_df = None

# Optional CO-PO map + indirect uploads (simple auto-guessed layouts)
cp_raw = ind_raw = None
cp_file = st.file_uploader("CO-PO map sheet (optional .xlsx/.csv)", type=["xlsx", "csv"], key="cp_upload")
if cp_file is not None and not check_upload(cp_file.name, cp_file.size, {"xlsx", "csv"}) \
        and not check_embedded_media(cp_file):
    try:
        cp_raw = (pd.read_csv(cp_file, dtype=str, keep_default_na=False) if cp_file.name.endswith(".csv")
                  else pd.read_excel(cp_file, dtype=str, keep_default_na=False, nrows=500))
        cp_raw.columns = [str(c).strip() for c in cp_raw.columns]
    except Exception as e:
        st.error(f"Could not read CO-PO map: {e}")
ind_file = st.file_uploader("Indirect scores sheet (optional .xlsx/.csv)", type=["xlsx", "csv"], key="ind_upload")
if ind_file is not None and not check_upload(ind_file.name, ind_file.size, {"xlsx", "csv"}) \
        and not check_embedded_media(ind_file):
    try:
        ind_raw = (pd.read_csv(ind_file, dtype=str, keep_default_na=False) if ind_file.name.endswith(".csv")
                   else pd.read_excel(ind_file, dtype=str, keep_default_na=False, nrows=2000))
        ind_raw.columns = [str(c).strip() for c in ind_raw.columns]
    except Exception as e:
        st.error(f"Could not read indirect sheet: {e}")

if raw_df is not None:
    st.subheader("Preview (first 10 rows, as uploaded)")
    st.dataframe(raw_df.head(10), use_container_width=True)

    profiles = load_mapping_profiles()
    prof_cols = st.columns(3)
    prof_name = prof_cols[0].text_input("Profile name", value="faculty_default")
    if prof_cols[1].button("Save mapping profile"):
        # Mapping widgets render below, but on this rerun their previous
        # selections live in session_state under fi_{field}_sel{i} keys.
        current = mapping_from_session(st.session_state)
        saved = save_mapping_profile(prof_name, current)
        st.success(f"Profile '{saved}' saved to local data/mapping_profiles.json (git-ignored).")
    chosen_profile = prof_cols[2].selectbox("Load profile", [""] + sorted(profiles.keys()))
    if st.button("Apply selected profile") and chosen_profile:
        st.session_state["fi_override"] = profiles.get(chosen_profile, {})
        st.rerun()

    guessed = auto_mapping(raw_df)
    override = st.session_state.get("fi_override", {})
    options = [""] + list(raw_df.columns)
    labels = {"roll": "Roll / student ID", "assessment": "Assessment (mid1/mid2/…)",
              "question": "Question ID", "obtained": "Marks obtained",
              "max": "Max marks", "co_code": "CO code (if in this sheet)",
              "final_code": "Faculty final code (CO/PO)", "final_value": "Faculty final value"}
    mapping = {}
    c1, c2 = st.columns(2)
    for i, field in enumerate(FIELDS):
        want = override.get(field) or guessed.get(field, "")
        idx = options.index(want) if want in options else 0
        with (c1 if i % 2 == 0 else c2):
            mapping[field] = st.selectbox(labels[field], options, index=idx, key=session_key(field, i))

    try:
        marks_df, co_map_df, final_df = normalize_marks(raw_df, mapping, pseudonymize=pseudonymize)
        norm_err = None
    except Exception as e:
        marks_df = co_map_df = final_df = None
        norm_err = str(e)
    if norm_err:
        st.error(norm_err)
    else:
        st.subheader("Normalized preview")
        st.dataframe(marks_df.head(20), use_container_width=True)
        st.caption(f"{len(marks_df)} mark row(s) · {len(co_map_df)} CO-question map row(s) · "
                   f"{len(final_df)} faculty final value(s).")
        if len(final_df):
            st.dataframe(final_df, use_container_width=True, hide_index=True)

        def _simple_map(df, fields):
            out = {}
            for f in fields:
                from src.faculty_import import guess_column
                out[f] = guess_column(df.columns, f)
            return out

        cp_df = pd.DataFrame(columns=["co_code", "po_code", "weight"])
        if cp_raw is not None and len(cp_raw):
            from src.faculty_import import guess_column as _g
            co_c = _g(cp_raw.columns, "co_code"); po_c = _g(cp_raw.columns, "final_code")
            w_c = next((c for c in cp_raw.columns if "weight" in str(c).lower()), "")
            if co_c and po_c and w_c:
                cp_df = pd.DataFrame({"co_code": cp_raw[co_c].astype(str).str.strip(),
                                      "po_code": cp_raw[po_c].astype(str).str.strip(),
                                      "weight": pd.to_numeric(cp_raw[w_c], errors="coerce")}).dropna()
        ind_df = pd.DataFrame(columns=["demo_roll", "co_code", "score_percent"])
        if ind_raw is not None and len(ind_raw):
            from src.faculty_import import guess_column as _g
            from src.pseudonym import pseudonymize_roll
            r_c = _g(ind_raw.columns, "roll"); co_c = _g(ind_raw.columns, "co_code")
            v_c = _g(ind_raw.columns, "final_value")
            if r_c and co_c and v_c:
                ind_df = pd.DataFrame({
                    "demo_roll": [pseudonymize_roll(r, enabled=pseudonymize) for r in ind_raw[r_c].astype(str)],
                    "co_code": ind_raw[co_c].astype(str).str.strip(),
                    "score_percent": pd.to_numeric(ind_raw[v_c], errors="coerce")}).dropna()

        if st.button("Validate + import marks/maps to DB", type="primary"):
            if not course_code:
                st.error("Enter a course code first (incomplete).")
            else:
                clean, errors, _complete = validate_marks(
                    marks_df, valid_subject_codes=None,
                    grain_cols=("demo_roll", "assessment", "question_id"),
                    subject_col=None)
                if clean is None or errors:
                    st.error("Validation failed — nothing saved:")
                    for e in (errors or ["no valid rows"]):
                        st.markdown(f"- {e}")
                else:
                    conn = get_connection()
                    try:
                        conn.execute("DELETE FROM question_marks WHERE course_code=?", (course_code,))
                        conn.execute("DELETE FROM co_question_map WHERE course_code=?", (course_code,))
                        conn.executemany(
                            "INSERT INTO question_marks (demo_roll, course_code, assessment, question_id, "
                            "marks_obtained, max_marks) VALUES (?,?,?,?,?,?)",
                            [(str(r["demo_roll"]), course_code, str(r["assessment"]), str(r["question_id"]),
                              float(r["marks_obtained"]), float(r["max_marks"])) for _, r in clean.iterrows()])
                        if len(co_map_df):
                            conn.executemany(
                                "INSERT OR REPLACE INTO co_question_map VALUES (?,?,?,?)",
                                [(course_code, str(r["assessment"]), str(r["question_id"]), str(r["co_code"]))
                                 for _, r in co_map_df.iterrows()])
                        if len(cp_df):
                            conn.execute("DELETE FROM co_po_map WHERE course_code=?", (course_code,))
                            conn.executemany(
                                "INSERT OR REPLACE INTO co_po_map VALUES (?,?,?,?)",
                                [(course_code, str(r["co_code"]), str(r["po_code"]), int(float(r["weight"])))
                                 for _, r in cp_df.iterrows()])
                        if len(ind_df):
                            conn.execute("DELETE FROM indirect_scores WHERE course_code=?", (course_code,))
                            conn.executemany(
                                "INSERT INTO indirect_scores (demo_roll, course_code, co_code, score_percent) "
                                "VALUES (?,?,?,?)",
                                [(str(r["demo_roll"]), course_code, str(r["co_code"]), float(r["score_percent"]))
                                 for _, r in ind_df.iterrows()])
                        conn.execute(
                            "INSERT OR IGNORE INTO courses (code, name, department_code, semester, academic_year) "
                            "VALUES (?,?,?,?,?)", (course_code, course_code, "CSD", 0, ""))
                        write_audit(conn, user["username"], "import_faculty_wizard", "question_marks",
                                    f"{course_code}:{faculty_file.name}")
                        conn.commit()
                        st.success(f"Imported {len(clean)} mark row(s) for {course_code} "
                                   f"(pseudonymized={pseudonymize}). Open Attainment Calculator to verify.")
                    except Exception as e:
                        conn.rollback()
                        st.error(f"Import failed (rolled back): {e}")
                    finally:
                        conn.close()

        st.markdown("**Known-answer fixture:** faculty final values become expected values verbatim.")
        if len(final_df) == 0:
            st.caption("Map 'Faculty final code/value' columns above to enable fixture building.")
        elif st.button("Build known-answer fixture from this sheet"):
            try:
                settings_now = load_attainment_settings()
            except Exception as e:
                st.error(f"Cannot snapshot settings: {e}")
                settings_now = {}
            if len(cp_df) == 0 and course_code:
                cp_db = load_df("SELECT co_code, po_code, weight FROM co_po_map WHERE course_code=?",
                                (course_code,))
                if len(cp_db):
                    cp_df = cp_db
            expected = {str(r["code"]): float(r["faculty_value"]) for _, r in final_df.iterrows()}
            fixture = build_fixture_dict(
                f"{course_code}_faculty", marks_df, co_map_df, cp_df, ind_df, expected, settings_now)
            path = save_fixture(fixture)
            conn = get_connection()
            try:
                write_audit(conn, user["username"], "build_fixture", "fixtures", str(path))
            finally:
                conn.close()
            st.success(f"Fixture saved locally: {path} (git-ignored). Expected values are the faculty's own, verbatim.")
    how_calculated(
        "Marks normalized per column mapping; attainment itself is computed only by src/attainment.py. "
        "Fixture expected values are the faculty sheet's final values, never recomputed by the app.",
        "faculty upload (+ question_marks/co maps on import)", "faculty_sheet")
else:
    st.info("Upload the faculty's existing CO-PO Excel/CSV to begin. Any layout works — you map the columns next.")
