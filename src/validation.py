"""Validation for manual / pasted / uploaded marks (no OCR).

Rule: invalid input is reported, never silently fixed. If errors exist
the caller must label the dataset incomplete and show the errors.
Checks: duplicate roll numbers (within the grain), missing values,
invalid subject/course codes, non-numeric marks, marks < 0 or > max.
"""
import io

import pandas as pd


def parse_pasted_excel(text: str) -> pd.DataFrame:
    """Parse tab-separated text pasted from Excel (or CSV fallback)."""
    if not text or not text.strip():
        return pd.DataFrame()
    sep = "\t" if "\t" in text else ","
    return pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)


def validate_marks(df: pd.DataFrame,
                     valid_subject_codes=None,
                     grain_cols=("demo_roll", "subject_code"),
                     roll_col="demo_roll",
                     subject_col="subject_code",
                     marks_col="marks_obtained",
                     max_col="max_marks",
                     required_cols=None):
    """Validate a marks DataFrame.

    Returns (clean_df, errors:list[str], is_complete:bool).
    clean_df has numeric marks coerced; rows are kept only if possible,
    but is_complete is False whenever any error was found.
    """
    errors = []
    if df is None or len(df) == 0:
        return df, ["Empty input: no rows to validate (incomplete)."], False

    required = required_cols or [c for c in (roll_col, subject_col, marks_col, max_col) if c]
    missing_cols = [c for c in required if c not in df.columns]
    if missing_cols:
        errors.append(f"Missing required column(s): {', '.join(missing_cols)} (incomplete).")
        return df, errors, False

    work = df.copy()
    for c in required:
        if c not in (marks_col, max_col) and work[c].dtype == object:
            work[c] = work[c].astype(str).str.strip()

    def _rows(mask):
        # Excel row numbers (header is row 1)
        return [int(i) + 2 for i in work.index[mask]][:15]

    # missing values (with row numbers) — blank numeric cells count as
    # missing too: a blank marks/max cell must never pass as 0 or NaN.
    for c in required:
        _s = work[c].astype(str).str.strip()
        mask = work[c].isna() | (_s == "") | (_s.str.lower() == "nan")
        if mask.any():
            errors.append(f"{int(mask.sum())} missing value(s) in column '{c}' "
                          f"at Excel row(s) {_rows(mask)} (incomplete).")

    # duplicate rolls at the grain
    present_grain = [c for c in grain_cols if c in work.columns]
    if present_grain:
        dup_mask = work.duplicated(subset=present_grain, keep=False)
        if dup_mask.any():
            dups = sorted(work.loc[dup_mask, roll_col].astype(str).unique())[:10]
            errors.append(
                f"Duplicate roll number(s) at grain {present_grain}: {', '.join(dups)} "
                f"at Excel row(s) {_rows(dup_mask)} (incomplete).")

    # invalid subject codes
    if valid_subject_codes is not None and subject_col in work.columns:
        valid = {str(s).strip() for s in valid_subject_codes}
        bad_mask = ~work[subject_col].astype(str).str.strip().isin(valid)
        if bad_mask.any():
            bad = sorted(work.loc[bad_mask, subject_col].astype(str).unique())
            errors.append(f"Invalid subject/course code(s): {', '.join(bad[:10])} "
                          f"at Excel row(s) {_rows(bad_mask)} (incomplete).")

    # numeric marks checks: non-blank but non-numeric values are errors
    # (blank values were already reported as missing above).
    for col in (marks_col, max_col):
        if col:
            coerced = pd.to_numeric(work[col], errors="coerce")
            _s = work[col].astype(str).str.strip()
            bad_mask = (coerced.isna() & work[col].notna()
                        & (_s != "") & (_s.str.lower() != "nan"))
            if bad_mask.any():
                errors.append(f"{int(bad_mask.sum())} non-numeric value(s) in '{col}' "
                              f"at Excel row(s) {_rows(bad_mask)} (incomplete).")
            work[col] = coerced
    if marks_col and max_col and marks_col in work.columns and max_col in work.columns:
        over_mask = work[marks_col] > work[max_col]
        if over_mask.any():
            errors.append(f"{int(over_mask.sum())} row(s) with marks above max_marks "
                          f"at Excel row(s) {_rows(over_mask)} (incomplete).")
        neg_mask = work[marks_col] < 0
        if neg_mask.any():
            errors.append(f"{int(neg_mask.sum())} row(s) with negative marks "
                          f"at Excel row(s) {_rows(neg_mask)} (incomplete).")

    return work, errors, len(errors) == 0
