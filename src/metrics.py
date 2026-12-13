"""Deterministic dashboard metrics — the ONLY source of numbers.

Every Streamlit chart calls a function here. Each function is a plain
formula (documented in the 'How was this calculated?' expanders).

Definitions (defaults in config; IQAC to lock — see docs/definitions-to-lock.md):
  pass        : marks_obtained >= pass_percent% of max_marks (default 40%)
  backlog (subject-wise) : count of result rows for a subject below pass
  backlog (student-wise) : count of DISTINCT demo_roll with >=1 backlog
  pass %      : 100 * passed rows / total rows      [denominator: all rows]
  placement % : reported with explicit denominators (see placement_funnel)
  attendance %: 100 * attended_sessions / total_sessions
"""
import pandas as pd


def _pct(df, col="marks_obtained", maxcol="max_marks", pass_percent=40.0):
    return 100.0 * df[col] / df[maxcol]


def add_pass_flag(df, pass_percent=40.0):
    if df is None or len(df) == 0:
        return df
    out = df.copy()
    out["pct"] = _pct(out, pass_percent=pass_percent)
    out["is_backlog"] = out["pct"] < float(pass_percent)
    out["is_pass"] = ~out["is_backlog"]
    return out


def backlog_summary(results, pass_percent=40.0, group_cols=("department_code",)):
    """Subject-wise backlog count + student-wise distinct count by group."""
    if results is None or len(results) == 0:
        return pd.DataFrame()
    df = add_pass_flag(results, pass_percent)
    rows = []
    for keys, g in df.groupby(list(group_cols)):
        if not isinstance(keys, tuple):
            keys = (keys,)
        row = dict(zip(group_cols, keys))
        row["total_rows"] = int(len(g))
        row["subjectwise_backlogs"] = int(g["is_backlog"].sum())
        row["studentwise_backlog_students"] = int(g.loc[g["is_backlog"], "demo_roll"].nunique())
        row["students_total"] = int(g["demo_roll"].nunique())
        rows.append(row)
    return pd.DataFrame(rows)


def pass_percent_by(results, pass_percent=40.0, group_cols=("department_code", "semester")):
    if results is None or len(results) == 0:
        return pd.DataFrame()
    df = add_pass_flag(results, pass_percent)
    out = (df.groupby(list(group_cols), as_index=False)
             .agg(total_rows=("is_pass", "size"), passed=("is_pass", "sum")))
    out["pass_percent"] = 100.0 * out["passed"] / out["total_rows"]
    return out


def attendance_by(attendance, group_cols=("department_code", "semester")):
    if attendance is None or len(attendance) == 0:
        return pd.DataFrame()
    out = (attendance.groupby(list(group_cols), as_index=False)
             .agg(attended=("attended_sessions", "sum"), total=("total_sessions", "sum")))
    out["attendance_percent"] = 100.0 * out["attended"] / out["total"]
    return out


def attendance_vs_pass(results, attendance, pass_percent=40.0,
                         group_cols=("department_code", "semester")):
    """Joined dept/semester view for the attendance-vs-pass% chart."""
    pp = pass_percent_by(results, pass_percent, group_cols)
    att = attendance_by(attendance, group_cols)
    if len(pp) == 0 or len(att) == 0:
        return pd.DataFrame(), True  # incomplete
    merged = pp.merge(att, on=list(group_cols), how="outer")
    incomplete = bool(merged["pass_percent"].isna().any()
                      or merged["attendance_percent"].isna().any())
    return merged, incomplete


STAGE_ORDER = ["eligible", "attended", "selected", "joined"]


def placement_funnel_by_department(placements):
    """Cumulative funnel. One row per student = furthest stage reached.

    eligible  = final-batch students in the (demo) placement table
    attended  = stage in {attended, selected, joined}
    selected  = stage in {selected, joined}
    joined    = stage = joined
    Denominators are printed in the UI — 'placement %' is meaningless
    without stating which one. See docs/definitions-to-lock.md.
    """
    if placements is None or len(placements) == 0:
        return pd.DataFrame()
    rows = []
    for dept, g in placements.groupby("department_code"):
        reached = g["stage"].apply(lambda s: STAGE_ORDER.index(s) if s in STAGE_ORDER else -1)
        rows.append({
            "department_code": dept,
            "eligible": int(len(g)),
            "attended": int((reached >= 1).sum()),
            "selected": int((reached >= 2).sum()),
            "joined": int((reached >= 3).sum()),
        })
    out = pd.DataFrame(rows)
    out["joined_of_eligible_pct"] = 100.0 * out["joined"] / out["eligible"].replace(0, pd.NA)
    return out


def placement_by_company(placements):
    if placements is None or len(placements) == 0:
        return pd.DataFrame()
    att = placements[placements["stage"].isin(["attended", "selected", "joined"])]
    if len(att) == 0:
        return pd.DataFrame()
    out = (att.groupby("company", as_index=False)
             .agg(attended=("demo_roll", "count"),
                  selected=("stage", lambda s: int(s.isin(["selected", "joined"]).sum())),
                  joined=("stage", lambda s: int((s == "joined").sum()))))
    return out.sort_values("joined", ascending=False)


def research_pivot(research):
    if research is None or len(research) == 0:
        return pd.DataFrame()
    return (research.pivot_table(index="department_code", columns="output_type",
                                 values="count", aggfunc="sum", fill_value=0)
            .reset_index())


def nirf_whatif(backlog_students, total_students, joined_pct,
                backlog_reduction_pct=0.0, recovery_factor=0.70):
    """SIMPLIFIED PROXY MODEL — NOT an official NIRF prediction.

    Assumptions (shown in the UI, editable by the user):
      baseline_on_time_pct = 100 * (students with NO backlog) / total
      cleared_students = backlog_students * reduction_rate * recovery_factor
      new_on_time_pct  = min(100, baseline + 100*cleared/total)
      proxy_score(0-100) = 0.70*on_time_pct + 0.30*joined_of_eligible_pct
                           (salary and other NIRF inputs held constant/ignored)
    """
    if total_students == 0:
        return {"incomplete": True}
    baseline = 100.0 * (total_students - backlog_students) / total_students
    cleared = backlog_students * (float(backlog_reduction_pct) / 100.0) * float(recovery_factor)
    new_rate = min(100.0, baseline + 100.0 * cleared / total_students)
    return {
        "incomplete": False,
        "baseline_on_time_pct": round(baseline, 2),
        "new_on_time_pct": round(new_rate, 2),
        "proxy_before": round(0.70 * baseline + 0.30 * float(joined_pct), 2),
        "proxy_after": round(0.70 * new_rate + 0.30 * float(joined_pct), 2),
        "assumed_cleared_students": round(cleared, 1),
    }
