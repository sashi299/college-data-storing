"""Department-level roll-up helpers (pure, testable).

Roll-up rule (config key `po_rollup_rule` in the DB config table):
  - "simple_average" (default): PO attainment = mean of the course-level
    PO attainments over courses that contribute to that PO. Each course
    counts equally, regardless of class size.
  - "weighted_by_students": weighted by the number of students with
    marks in that course (question_marks nunique demo_roll).
The rule in force is always labelled on the page/report. It is a
documented local choice, not an NBA-prescribed roll-up.
"""
import pandas as pd

from src.attainment import _level

RULES = ("simple_average", "weighted_by_students")


def rollup_po_attainment(per_course, rule="simple_average", cfg=None):
    """Roll course-level PO attainment up to department level.

    per_course: list of {"course_code", "po_df", "students"} where po_df
    has po_code + attainment_pct (from compute_attainment).
    Returns DataFrame: po_code, attainment_pct, level, courses_contributing, rule.
    """
    if rule not in RULES:
        raise ValueError(f"po_rollup_rule must be one of {RULES} (got {rule!r}).")
    rows = {}
    for entry in per_course or []:
        po_df = entry.get("po_df")
        if po_df is None or len(po_df) == 0:
            continue
        students = max(1, int(entry.get("students") or 1))
        for _, r in po_df.iterrows():
            code = str(r["po_code"])
            weight = students if rule == "weighted_by_students" else 1.0
            acc = rows.setdefault(code, {"num": 0.0, "den": 0.0, "courses": []})
            acc["num"] += weight * float(r["attainment_pct"])
            acc["den"] += weight
            acc["courses"].append(str(entry.get("course_code", "")))
    out = []
    for code in sorted(rows):
        acc = rows[code]
        pct_raw = acc["num"] / acc["den"] if acc["den"] else None
        out.append({
            "po_code": code,
            "attainment_pct": round(pct_raw, 2) if pct_raw is not None else None,
            "level": _level(pct_raw, cfg) if (cfg is not None and pct_raw is not None) else None,
            "courses_contributing": ", ".join(acc["courses"]),
            "rule": rule,
        })
    return pd.DataFrame(out, columns=["po_code", "attainment_pct", "level",
                                       "courses_contributing", "rule"])
