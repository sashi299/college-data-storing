"""Faculty-sheet import helpers: column guessing, normalization, mapping
profiles, and known-answer fixture building.

A fixture stores the faculty's own final CO/PO values VERBATIM as expected
values (never recomputed by the app), the marks/maps/indirect rows, and the
settings snapshot they were produced under. Fixtures live in
data/fixtures/ (gitignored) and are auto-discovered by
tests/test_faculty_fixtures.py.
"""
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from src.db import ROOT
from src.pseudonym import pseudonymize_roll

FIXTURES_DIR = ROOT / "data" / "fixtures"
PROFILES_PATH = ROOT / "data" / "mapping_profiles.json"

FIELDS = ["roll", "assessment", "question", "obtained", "max",
          "co_code", "final_code", "final_value"]
_GUESSES = {
    "roll": (("roll",), ("student",), ("reg", "no")),
    "assessment": (("assessment",), ("exam",), ("test",)),
    "question": (("question",), ("q_no", "qno", "q no"), ("item",)),
    "obtained": (("obtained", "secured", "marks_scored"), ("score_obtained",), ("marks",)),
    "max": (("max", "maximum"), ("full_marks",), ("total_marks",)),
    "co_code": (("co_code", "course outcome"), ("co",)),
    "final_code": (("faculty_co", "final_co"), ("co_or_po", "co/po"), ("code",)),
    "final_value": (("faculty_value", "faculty"), ("final_value", "attainment"), ("value", "percent")),
}


def guess_column(columns, field):
    cols = [str(c) for c in columns]
    lowers = {c.lower(): c for c in cols}
    for group in _GUESSES.get(field, ()):  # groups in priority order
        for low, orig in lowers.items():
            if any(k in low for k in group):
                return orig
    return ""


def auto_mapping(df: pd.DataFrame) -> dict:
    return {f: guess_column(df.columns, f) for f in FIELDS}


def session_key(field, index):
    """Session-state key of the wizard mapping selectbox for a field.

    The widgets in views/10_Faculty_Import_Wizard.py are keyed
    ``fi_{field}_sel{i}`` (i = position in FIELDS) — the profile-save
    handler must read exactly these keys (regression: it used to read
    ``fi_{field}``, which never exists, so profiles saved blank).
    """
    return f"fi_{field}_sel{index}"


def mapping_from_session(session_state) -> dict:
    """Current wizard column mapping from selectbox session keys."""
    out = {}
    for i, f in enumerate(FIELDS):
        v = session_state.get(session_key(f, i), session_state.get(f"fi_{f}", ""))
        out[f] = str(v or "")
    return out


def normalize_marks(df: pd.DataFrame, mapping: dict, pseudonymize=True, salt=None, salt_path=None):
    """Return (marks_df, co_map_df, final_df) from a mapped faculty sheet.

    marks_df columns: demo_roll, assessment, question_id, marks_obtained, max_marks
    co_map_df columns: assessment, question_id, co_code (empty if not mapped)
    final_df columns: code, faculty_value (empty if final cols not mapped)
    """
    def col(field):
        name = (mapping or {}).get(field) or ""
        return df[name] if name and name in df.columns else None

    roll = col("roll")
    obtained = col("obtained")
    maxm = col("max")
    if roll is None or obtained is None or maxm is None:
        raise ValueError("Mapping must include roll, obtained and max mark columns (incomplete).")
    n = len(df)
    assessment = col("assessment")
    question = col("question")
    marks = pd.DataFrame({
        "demo_roll": [pseudonymize_roll(r, salt=salt, enabled=pseudonymize, salt_path=salt_path)
                      for r in roll.astype(str)],
        "assessment": (assessment.astype(str).str.strip() if assessment is not None
                       else pd.Series(["mid1"] * n)),
        "question_id": (question.astype(str).str.strip() if question is not None
                        else pd.Series(["Q1"] * n)),
        "marks_obtained": pd.to_numeric(obtained, errors="coerce"),
        "max_marks": pd.to_numeric(maxm, errors="coerce"),
    })
    marks["assessment"] = marks["assessment"].replace({"": "mid1", "nan": "mid1"})
    marks["question_id"] = marks["question_id"].replace({"": "Q1", "nan": "Q1"})
    # Blank/non-numeric marks rows are KEPT (NaN after coercion) so
    # validate_marks can flag them with the source Excel row number and
    # block the import — never silently dropped or treated as 0.
    # The original row index is preserved for the same reason.

    co_map = pd.DataFrame(columns=["assessment", "question_id", "co_code"])
    co_col = col("co_code")
    if co_col is not None and question is not None:
        co_map = pd.DataFrame({
            "assessment": marks["assessment"],
            "question_id": marks["question_id"],
            "co_code": co_col.astype(str).str.strip().loc[marks.index] if len(co_col) == len(df) else [],
        })
        co_map = co_map[(co_map["co_code"].str.match(r"^CO\d+$", na=False))]
        co_map = co_map.drop_duplicates()

    final = pd.DataFrame(columns=["code", "faculty_value"])
    fcode, fval = col("final_code"), col("final_value")
    if fcode is not None and fval is not None:
        final = pd.DataFrame({
            "code": fcode.astype(str).str.strip(),
            "faculty_value": pd.to_numeric(fval, errors="coerce"),
        }).dropna(subset=["faculty_value"])
        final = final[(final["code"] != "") & (final["code"].str.lower() != "nan")]
        final = final.drop_duplicates(subset=["code"], keep="first").reset_index(drop=True)
    return marks, co_map.reset_index(drop=True), final


def _sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "fixture")).strip("_")
    return cleaned or "fixture"


def load_mapping_profiles(path=None) -> dict:
    p = Path(path) if path else PROFILES_PATH
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def save_mapping_profile(name: str, mapping: dict, path=None) -> str:
    p = Path(path) if path else PROFILES_PATH
    profiles = load_mapping_profiles(p)
    profiles[_sanitize_name(name)] = {k: str(v or "") for k, v in mapping.items()}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(profiles, indent=2), encoding="utf-8")
    return _sanitize_name(name)


def build_fixture_dict(name, marks, co_question_map, co_po_map, indirect_scores,
                       expected_values: dict, settings: dict) -> dict:
    def records(df):
        return [] if df is None or len(df) == 0 else df.to_dict(orient="records")

    return {
        "name": _sanitize_name(name),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "created_from": "faculty_sheet",
        "settings": {k: (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                     for k, v in (settings or {}).items()},
        "marks": records(marks),
        "co_question_map": records(co_question_map),
        "co_po_map": records(co_po_map),
        "indirect_scores": records(indirect_scores),
        # Faculty final values, verbatim. NEVER recomputed or edited by the app.
        "expected_values": {str(k): float(v) for k, v in (expected_values or {}).items()},
    }


def save_fixture(fixture: dict, fixtures_dir=None) -> Path:
    d = Path(fixtures_dir) if fixtures_dir else FIXTURES_DIR
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = d / f"{_sanitize_name(fixture.get('name', 'fixture'))}_{stamp}.json"
    path.write_text(json.dumps(fixture, indent=2, default=str), encoding="utf-8")
    return path


def load_fixtures(fixtures_dir=None) -> list:
    d = Path(fixtures_dir) if fixtures_dir else FIXTURES_DIR
    out = []
    if not d.exists():
        return out
    for path in sorted(d.glob("*.json")):
        try:
            out.append((path, json.loads(path.read_text(encoding="utf-8"))))
        except (ValueError, OSError):
            continue
    return out
