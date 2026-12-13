"""Excel template generation + workbook import for the Attainment pilot.

One workbook, five sheets: Marks, CO_Question_Map, CO_PO_Map,
Indirect_Scores, Settings (read-only echo of DB config — never imported).
Import validates everything first (row-numbered errors); on any error
nothing is saved. On success, question marks + maps for the included
course(s) are replaced and an uploads_audit row is written.
"""
import io
import re
from datetime import datetime

import pandas as pd

from src.db import write_audit
from src.security import check_embedded_media
from src.settings import ATTAINMENT_KEYS
from src.validation import validate_marks

MARKS_COLUMNS = ["course_code", "demo_roll", "assessment", "question_id",
                 "marks_obtained", "max_marks"]
CO_Q_COLUMNS = ["course_code", "assessment", "question_id", "co_code"]
CO_PO_COLUMNS = ["course_code", "co_code", "po_code", "weight"]
INDIRECT_COLUMNS = ["course_code", "demo_roll", "co_code", "score_percent"]
REQUIRED_SHEETS = {
    "Marks": MARKS_COLUMNS,
    "CO_Question_Map": CO_Q_COLUMNS,
    "CO_PO_Map": CO_PO_COLUMNS,
    "Indirect_Scores": INDIRECT_COLUMNS,
}
_CO_RE = re.compile(r"^CO\d+$")
_PO_RE = re.compile(r"^(PO\d+|PSO\d+)$")
_ASSESSMENTS = {"mid1", "mid2", "assignment", "external"}


def build_template_bytes(settings: dict, course_code: str = "") -> bytes:
    """Blank template workbook (headers only) + Settings echo from DB config."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        pd.DataFrame(columns=MARKS_COLUMNS).to_excel(xl, sheet_name="Marks", index=False)
        pd.DataFrame(columns=CO_Q_COLUMNS).to_excel(xl, sheet_name="CO_Question_Map", index=False)
        pd.DataFrame(columns=CO_PO_COLUMNS).to_excel(xl, sheet_name="CO_PO_Map", index=False)
        pd.DataFrame(columns=INDIRECT_COLUMNS).to_excel(xl, sheet_name="Indirect_Scores", index=False)
        rows = [(k, settings.get(k, "")) for k in ATTAINMENT_KEYS]
        rows.append(("settings_status", settings.get("settings_status", "")))
        rows.append(("course_code_hint", course_code or ""))
        rows.append(("note", "READ-ONLY ECHO of DB config. Edit settings in the UI Settings section, not here."))
        pd.DataFrame(rows, columns=["setting", "value"]).to_excel(xl, sheet_name="Settings", index=False)
    return buf.getvalue()


def parse_workbook(source) -> dict:
    """Parse an uploaded .xlsx (bytes/file-like) into {sheet: DataFrame[str]}.

    Workbooks with embedded media (xl/media/*) are rejected before parsing:
    openpyxl would otherwise Pillow-decode the images during load.
    """
    _media_err = check_embedded_media(source)
    if _media_err:
        raise ValueError(_media_err)
    if isinstance(source, (bytes, bytearray)):
        source = io.BytesIO(bytes(source))
    raw = pd.read_excel(source, sheet_name=None, dtype=str, keep_default_na=False, engine="openpyxl")
    out = {}
    for name, df in raw.items():
        df = df.copy()
        df.columns = [str(c).strip() for c in df.columns]
        out[str(name).strip()] = df
    return out


def _row_errors(sheet, df, check_fn):
    errs = []
    for i, r in df.iterrows():
        for msg in check_fn(r):
            errs.append(f"{sheet} Excel row {int(i) + 2}: {msg}")
    return errs


def validate_workbook(sheets: dict, valid_course_codes=None):
    """Return (errors:list[str]). Row-numbered; empty list = valid."""
    errors = []
    for sheet, required in REQUIRED_SHEETS.items():
        if sheet not in sheets:
            errors.append(f"Missing sheet '{sheet}' (incomplete).")
            continue
        missing = [c for c in required if c not in sheets[sheet].columns]
        if missing:
            errors.append(f"{sheet}: missing column(s) {missing} (incomplete).")
    if errors:
        return errors

    valid_courses = {str(c).strip() for c in valid_course_codes} if valid_course_codes else None

    def course_ok(v):
        return valid_courses is None or str(v).strip() in valid_courses

    marks = sheets["Marks"]
    if len(marks):
        _clean, merrs, _complete = validate_marks(
            marks, valid_subject_codes=valid_courses,
            grain_cols=("demo_roll", "assessment", "question_id"),
            subject_col="course_code")
        errors.extend(f"Marks: {e}" for e in merrs)

        def check_marks(r):
            msgs = []
            if str(r.get("assessment", "")).strip() not in _ASSESSMENTS:
                msgs.append(f"invalid assessment '{r.get('assessment')}' (expected mid1/mid2/assignment/external)")
            if not str(r.get("question_id", "")).strip():
                msgs.append("missing question_id")
            return msgs
        errors.extend(_row_errors("Marks", marks, check_marks))

    cq = sheets["CO_Question_Map"]
    if len(cq):
        if cq.duplicated(subset=["course_code", "assessment", "question_id"]).any():
            errors.append("CO_Question_Map: duplicate (course, assessment, question) row(s) (incomplete).")

        def check_cq(r):
            msgs = []
            if not course_ok(r.get("course_code")):
                msgs.append(f"invalid course_code '{r.get('course_code')}'")
            if str(r.get("assessment", "")).strip() not in _ASSESSMENTS:
                msgs.append(f"invalid assessment '{r.get('assessment')}'")
            if not _CO_RE.match(str(r.get("co_code", "")).strip()):
                msgs.append(f"invalid co_code '{r.get('co_code')}' (expected CO<digit>)")
            if not str(r.get("question_id", "")).strip():
                msgs.append("missing question_id")
            return msgs
        errors.extend(_row_errors("CO_Question_Map", cq, check_cq))

    cp = sheets["CO_PO_Map"]
    if len(cp):
        if cp.duplicated(subset=["course_code", "co_code", "po_code"]).any():
            errors.append("CO_PO_Map: duplicate (course, CO, PO) row(s) (incomplete).")

        def check_cp(r):
            msgs = []
            if not course_ok(r.get("course_code")):
                msgs.append(f"invalid course_code '{r.get('course_code')}'")
            if not _CO_RE.match(str(r.get("co_code", "")).strip()):
                msgs.append(f"invalid co_code '{r.get('co_code')}'")
            if not _PO_RE.match(str(r.get("po_code", "")).strip()):
                msgs.append(f"invalid po_code '{r.get('po_code')}' (expected PO<n>/PSO<n>)")
            try:
                w = float(r.get("weight"))
                if not (0 <= w <= 3):
                    msgs.append(f"weight {w} out of range 0..3")
            except (TypeError, ValueError):
                msgs.append(f"weight '{r.get('weight')}' is not numeric")
            return msgs
        errors.extend(_row_errors("CO_PO_Map", cp, check_cp))

    ind = sheets["Indirect_Scores"]
    if len(ind):
        def check_ind(r):
            msgs = []
            if not course_ok(r.get("course_code")):
                msgs.append(f"invalid course_code '{r.get('course_code')}'")
            if not _CO_RE.match(str(r.get("co_code", "")).strip()):
                msgs.append(f"invalid co_code '{r.get('co_code')}'")
            if not str(r.get("demo_roll", "")).strip():
                msgs.append("missing demo_roll")
            try:
                v = float(r.get("score_percent"))
                if not (0 <= v <= 100):
                    msgs.append(f"score_percent {v} out of range 0..100")
            except (TypeError, ValueError):
                msgs.append(f"score_percent '{r.get('score_percent')}' is not numeric")
            return msgs
        errors.extend(_row_errors("Indirect_Scores", ind, check_ind))
    return errors


def import_workbook_to_db(conn, sheets: dict, uploaded_by: str, source_file: str):
    """Replace marks/maps/indirect for included courses. Assumes validated.
    Writes an uploads_audit row. Returns {course: counts}."""
    marks = sheets["Marks"].copy()
    marks["marks_obtained"] = pd.to_numeric(marks["marks_obtained"])
    marks["max_marks"] = pd.to_numeric(marks["max_marks"])
    courses = sorted({str(c).strip() for c in marks["course_code"].unique() if str(c).strip()})
    counts = {}
    try:
        for course in courses:
            conn.execute("DELETE FROM question_marks WHERE course_code=?", (course,))
            conn.execute("DELETE FROM co_question_map WHERE course_code=?", (course,))
            conn.execute("DELETE FROM co_po_map WHERE course_code=?", (course,))
            conn.execute("DELETE FROM indirect_scores WHERE course_code=?", (course,))
        if len(marks):
            conn.executemany(
                "INSERT INTO question_marks (demo_roll, course_code, assessment, question_id,"
                " marks_obtained, max_marks) VALUES (?,?,?,?,?,?)",
                [(str(r["demo_roll"]).strip(), str(r["course_code"]).strip(),
                  str(r["assessment"]).strip(), str(r["question_id"]).strip(),
                  float(r["marks_obtained"]), float(r["max_marks"])) for _, r in marks.iterrows()])
        cq = sheets["CO_Question_Map"]
        if len(cq):
            conn.executemany(
                "INSERT OR REPLACE INTO co_question_map VALUES (?,?,?,?)",
                [(str(r["course_code"]).strip(), str(r["assessment"]).strip(),
                  str(r["question_id"]).strip(), str(r["co_code"]).strip()) for _, r in cq.iterrows()])
        cp = sheets["CO_PO_Map"]
        if len(cp):
            conn.executemany(
                "INSERT OR REPLACE INTO co_po_map VALUES (?,?,?,?)",
                [(str(r["course_code"]).strip(), str(r["co_code"]).strip(),
                  str(r["po_code"]).strip(), int(float(r["weight"]))) for _, r in cp.iterrows()])
        ind = sheets["Indirect_Scores"]
        if len(ind):
            conn.executemany(
                "INSERT INTO indirect_scores (demo_roll, course_code, co_code, score_percent)"
                " VALUES (?,?,?,?)",
                [(str(r["demo_roll"]).strip(), str(r["course_code"]).strip(),
                  str(r["co_code"]).strip(), float(r["score_percent"])) for _, r in ind.iterrows()])
        # ensure courses exist for any imported course not yet registered
        for course in courses:
            conn.execute(
                "INSERT OR IGNORE INTO courses (code, name, department_code, semester, academic_year)"
                " VALUES (?,?,?,?,?)",
                (course, course, "CSD", 0, ""))
        total = int(len(marks))
        conn.execute(
            "INSERT INTO uploads_audit (source_file, dataset, uploaded_by, uploaded_at, row_count, status)"
            " VALUES (?,?,?,?,?,?)",
            (source_file, "question_marks", uploaded_by,
             datetime.now().strftime("%Y-%m-%d %H:%M"), total, "ok"))
        write_audit(conn, uploaded_by, "import_workbook", "question_marks", source_file)
        conn.commit()
        for course in courses:
            counts[course] = {
                "marks": int((marks["course_code"].astype(str).str.strip() == course).sum()),
                "co_question_map": int((cq["course_code"].astype(str).str.strip() == course).sum()) if len(cq) else 0,
                "co_po_map": int((cp["course_code"].astype(str).str.strip() == course).sum()) if len(cp) else 0,
            }
    except Exception:
        conn.rollback()
        raise
    return counts
