"""Exam-cell results import normalization (mapping-profile style).

Input: a results export DataFrame (any layout) + column mapping.
Output: subject_results-shaped DataFrame ready for validate_marks(),
with roll numbers pseudonymized by default.
"""
import pandas as pd

from src.pseudonym import pseudonymize_roll

FIELDS = ["roll", "subject_code", "subject_name", "semester", "obtained",
          "max", "batch", "academic_year", "department_code"]
_KEYWORDS = {
    "roll": ("roll", "student", "reg"),
    "subject_code": ("subject_code", "subject code", "course_code", "subject"),
    "subject_name": ("subject_name", "subject name", "title"),
    "semester": ("semester", "sem"),
    "obtained": ("obtained", "secured", "marks", "score"),
    "max": ("max", "full", "total"),
    "batch": ("batch", "passing_year", "admission"),
    "academic_year": ("academic_year", "academic year", "year", "ay"),
    "department_code": ("department", "dept"),
}


def guess_field(columns, field):
    words = _KEYWORDS.get(field, ())
    for col in columns:
        low = str(col).lower()
        if any(w in low for w in words):
            return str(col)
    return ""


def auto_results_mapping(df) -> dict:
    return {f: guess_field(df.columns, f) for f in FIELDS}


def normalize_results(df: pd.DataFrame, mapping: dict, pseudonymize=True, salt=None,
                      department_default="CSD") -> pd.DataFrame:
    def col(field):
        name = (mapping or {}).get(field) or ""
        return df[name] if name and name in df.columns else None

    roll, subj = col("roll"), col("subject_code")
    obt, maxm = col("obtained"), col("max")
    if roll is None or subj is None or obt is None or maxm is None:
        raise ValueError("Results mapping must include roll, subject_code, obtained and max columns (incomplete).")
    n = len(df)

    def series(field, default):
        c = col(field)
        return c.astype(str).str.strip() if c is not None else pd.Series([default] * n)

    out = pd.DataFrame({
        "demo_roll": [pseudonymize_roll(r, salt=salt, enabled=pseudonymize) for r in roll.astype(str)],
        "department_code": series("department_code", department_default).replace({"": department_default, "nan": department_default}),
        "batch": series("batch", "UNKNOWN").replace({"": "UNKNOWN", "nan": "UNKNOWN"}),
        "academic_year": series("academic_year", "").replace({"nan": ""}),
        "semester": pd.to_numeric(series("semester", "0"), errors="coerce"),
        "subject_code": subj.astype(str).str.strip(),
        "subject_name": series("subject_name", "").replace({"": "nan"}),
        "marks_obtained": pd.to_numeric(obt, errors="coerce"),
        "max_marks": pd.to_numeric(maxm, errors="coerce"),
    })
    out.loc[out["subject_name"].isin(["", "nan"]), "subject_name"] = out["subject_code"]
    # Blank/non-numeric marks (and blank roll/subject) rows are KEPT so
    # validate_marks flags them with the source row number and blocks the
    # import — never silently dropped or treated as 0. Original index kept.
    return out
